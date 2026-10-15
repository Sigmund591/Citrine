# Citrine
# src/tui/controllers/session_controller.py
# Purpose: Session loading and timeline reconstruction controller.

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.tui.app import CitrineOS

logger = logging.getLogger("citrine.session")


class SessionController:
    """Controls loading historical sessions from disk into the chat timeline."""

    def __init__(self, app: CitrineOS):
        self.app = app

    async def create_new_session(self) -> str:
        """Create a new session, re-bind scribe, tool executor, and agent."""
        from src.core.paths import get_session_dir
        from src.memory.memory_scribe import MemoryScribe
        from src.memory.session_store import generate_session_id

        workspace_context = getattr(self.app, "workspace_context", None)
        workspace_root = workspace_context.workspace_root if workspace_context else Path.cwd().resolve()

        session_id = generate_session_id(
            is_taken=lambda s_id: get_session_dir(workspace_root, s_id).exists(),
        )
        self.app.session_id = session_id
        self.app.scribe = MemoryScribe(workspace_root, session_id)
        await self.app.scribe.initialize()

        if workspace_context:
            workspace_context.bind_session(self.app.session_id, self.app.scribe)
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

        workspace_context = getattr(self.app, "workspace_context", None)
        if not workspace_context:
            logger.error("Cannot load session: no workspace_context found on host.")
            return

        workspace_root: Path = workspace_context.workspace_root

        self.app.update_status(f"Loading session {session_id}...")

        # 1. Clear current chat UI without notification spam
        self.app.action_clear_chat(notify=False)

        # 2. Update session variables
        self.app.session_id = session_id
        self.app.scribe = MemoryScribe(workspace_root, session_id)
        await self.app.scribe.initialize()

        workspace_context.bind_session(self.app.session_id, self.app.scribe)
        agent = getattr(self.app, "agent", None)
        if agent:
            agent.scribe = self.app.scribe

        # 3. Load latest turn's chat_history.json
        from src.memory.session_store import load_session_log

        session_log = load_session_log(workspace_root, session_id)
        history_loaded = False
        if session_log is not None:
            self.app.session_log = session_log
            history_loaded = True

        # 4. Re-mount UI visually
        if history_loaded and self.app.session_log.events:
            panel = getattr(self.app, "_panel", None)
            if panel:
                panel.display = True

            from src.tui.widgets.messages import (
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

                content = event.display_text
                timestamp = event.timestamp

                if role == "user":
                    turn_num = event.turn
                    if timeline:
                        await timeline.mount(
                            TurnHeader(turn_number=turn_num, timestamp=timestamp)
                        )
                        await timeline.mount(UserMessage(content, timestamp=timestamp))
                elif role == "assistant":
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

            # Last persisted turn; on_history_input_submitted increments before the next prompt.
            self.app.turn_count = self.app.session_log.events[-1].turn
            self.app._sync_turn_count()
            if timeline:
                timeline.scroll_end(animate=False)
            self.app.update_status("Idle")
        else:
            self.app.update_status("Idle")
            self.app.info("Created new session context for older session.")
