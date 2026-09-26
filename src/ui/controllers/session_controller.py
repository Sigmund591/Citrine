# Citrine v0.5.0
# src/ui/controllers/session_controller.py
# Purpose: Session loading and timeline reconstruction controller.

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from main import CitrineOS

logger = logging.getLogger("citrine.session")


class SessionController:
    """Controls loading historical sessions from disk into the chat timeline."""

    def __init__(self, app: CitrineOS):
        self.app = app

    async def create_new_session(self) -> str:
        """Create a new session, re-bind scribe, tool executor, and agent."""
        from datetime import UTC, datetime

        from src.memory.memory_scribe import MemoryScribe

        tool_executor = getattr(self.app, "tool_executor", None)
        workspace_root = tool_executor.workspace_root if tool_executor else Path.cwd().resolve()

        session_id = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        self.app.session_id = session_id
        self.app.scribe = MemoryScribe(workspace_root, session_id)
        await self.app.scribe.initialize()

        self.app.turns_folder = str(self.app.scribe.turns_dir)
        if tool_executor:
            tool_executor.bind_session(self.app.session_id, self.app.scribe)
        agent = getattr(self.app, "agent", None)
        if agent:
            agent.scribe = self.app.scribe
        return session_id

    async def load_session(self, session_id: str) -> None:
        """Load an existing session from disk and re-render it in the timeline.

        Steps:
          1. Clear the current chat UI.
          2. Re-initialise the MemoryScribe for the selected session.
          3. Load the most recent chat_history.json from turns/.
          4. Re-mount message widgets for user, assistant, and tool messages.
        """
        from src.memory.memory_scribe import MemoryScribe

        tool_executor = getattr(self.app, "tool_executor", None)
        if not tool_executor:
            logger.error("Cannot load session: no tool_executor found on host.")
            return

        workspace_root: Path = tool_executor.workspace_root

        self.app.update_status(f"Loading session {session_id}...")

        # 1. Clear current chat UI without notification spam
        self.app.action_clear_chat(notify=False)

        # 2. Update session variables
        self.app.session_id = session_id
        self.app.scribe = MemoryScribe(workspace_root, session_id)
        await self.app.scribe.initialize()

        self.app.turns_folder = str(self.app.scribe.turns_dir)
        tool_executor.bind_session(self.app.session_id, self.app.scribe)
        agent = getattr(self.app, "agent", None)
        if agent:
            agent.scribe = self.app.scribe

        # 3. Load latest turn's chat_history.json
        history_loaded = False
        if self.app.scribe.turns_dir.exists():
            turns = sorted(list(self.app.scribe.turns_dir.glob("turn_*")))
            if turns:
                latest_turn = turns[-1]
                history_file = latest_turn / "chat_history.json"
                if history_file.exists():
                    try:
                        from src.agents.session_log import SessionLog

                        self.app.session_log = SessionLog.from_disk(history_file)
                        history_loaded = True
                    except Exception as e:
                        logger.error(f"Failed to load chat_history.json: {e}")

        # 4. Re-mount UI visually
        if history_loaded and self.app.session_log.events:
            panel = getattr(self.app, "_panel", None)
            if panel:
                panel.display = True

            from src.ui.widgets.messages import (
                AgentMessage,
                SystemMessage,
                TurnHeader,
                UserMessage,
            )

            timeline = getattr(self.app, "_timeline", None)
            for event in self.app.session_log.events:
                role = event.kind
                if role in ("system", "system_notice"):
                    continue

                content = event.content or ""
                timestamp = event.timestamp

                if role == "user":
                    turn_num = event.turn
                    if timeline:
                        await timeline.mount(
                            TurnHeader(turn_number=turn_num, timestamp=timestamp)
                        )
                        await timeline.mount(UserMessage(content, timestamp=timestamp))
                elif role == "assistant":
                    if not content.strip() and event.tool_calls:
                        continue  # Skip empty assistant messages that just make tool calls

                    if content.strip():
                        agent_msg = AgentMessage(content=content, title="Agent")
                        if timeline:
                            await timeline.mount(agent_msg)
                        agent_msg.finalize_stream()
                elif role == "tool":
                    tool_name = event.name or "unknown"
                    is_error = (
                        content.startswith("<tool_response>\n[TOOL ERROR]")
                        or content.startswith("[TOOL ERROR]")
                    )
                    icon = "✗" if is_error else "✓"
                    level = "error" if is_error else "info"
                    tool_msg = SystemMessage(
                        content=f"{icon} {tool_name} → {len(content):,} chars",
                        level=level,
                    )
                    if timeline:
                        await timeline.mount(tool_msg)

            self.app.turn_count = self.app.session_log.events[-1].turn + 1
            if timeline:
                timeline.scroll_end(animate=False)
            self.app.update_status("Idle")
        else:
            self.app.update_status("Idle")
            self.app.info("Created new session context for older session.")
