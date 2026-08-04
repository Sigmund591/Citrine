# Citrine v0.2.0
# src/ui/mixins/session_mixin.py
# Purpose: Session loading logic extracted from CitrineOS to keep the god
#          class smaller and this 90-line method independently testable.
#
# Owns:
#   - load_session(): disk-to-timeline re-rendering for session restore.
#   - MemoryScribe re-initialization on session switch.
#   - Re-mounting user, assistant, and tool messages from SessionLog events.
#
# Does NOT own:
#   - SessionPanel widget or click dispatch (session_panel.py).
#   - SessionLog serialization (session_log.py).
#   - Agent logic or tool execution.
#
# Usage:
#   class CitrineOS(UIBridgeMixin, MurmurMixin, SessionMixin, App):
#       ...

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from src.memory.memory_scribe import MemoryScribe
    from src.agents.session_log import SessionLog

logger = logging.getLogger("citrine.session")


class _SessionHost(Protocol):
    """Structural interface that the host class (CitrineOS) must satisfy.

    Declared only for type-checker visibility — never instantiated at runtime.
    Annotating ``self`` in ``load_session`` as ``_SessionHost`` lets Pyright
    resolve attribute access on host-class methods and state without touching
    the runtime MRO.

    All signatures must exactly match the real implementations on CitrineOS /
    UIBridgeMixin so the Protocol assignment check in main.py passes.
    """

    # ── State attributes set/read by load_session ──────────────────────────
    session_log: 'SessionLog'
    turn_count: int
    session_id: str | None
    scribe: MemoryScribe | None
    turns_folder: str | None

    # ── Methods called from load_session ───────────────────────────────────
    def update_status(self, state=None, tps=None, ctx_pct=None) -> None: ...
    def action_clear_chat(self, notify: bool = True) -> None: ...
    def info(self, msg: str) -> None: ...


class SessionMixin:
    """Mixin that handles session loading from disk into the chat timeline.

    Pull this into ``CitrineOS`` via the MRO:
        class CitrineOS(UIBridgeMixin, MurmurMixin, SessionMixin, App): ...

    The ``load_session`` coroutine must be called from an ``async`` context
    (e.g. from ``on_session_panel_session_selected``).
    """

    session_id: str | None
    scribe: "MemoryScribe | None"
    turns_folder: str | None

    async def load_session(self: _SessionHost, session_id: str) -> None:
        """Load an existing session from disk and re-render it in the timeline.

        Steps:
          1. Clear the current chat UI.
          2. Re-initialise the MemoryScribe for the selected session.
          3. Load the most recent ``chat_history.json`` from ``turns/``.
          4. Re-mount message widgets for user, assistant, and tool messages.
        """
        from pathlib import Path
        from src.memory.memory_scribe import MemoryScribe

        tool_executor = getattr(self, "tool_executor", None)
        if not tool_executor:
            logger.error("Cannot load session: no tool_executor found on host.")
            return

        workspace_root: Path = tool_executor.workspace_root

        self.update_status(f"Loading session {session_id}...")

        # 1. Clear current chat UI without notification spam
        self.action_clear_chat(notify=False)

        # 2. Update session variables
        self.session_id = session_id
        self.scribe = MemoryScribe(workspace_root, session_id)
        await self.scribe.initialize()

        self.turns_folder = str(self.scribe.turns_dir)
        tool_executor = getattr(self, "tool_executor", None)
        if tool_executor is not None:
            tool_executor.bind_session(self.session_id)
        agent = getattr(self, "agent", None)
        if agent:
            agent.scribe = self.scribe

        # 3. Load latest turn's chat_history.json
        history_loaded = False
        if self.scribe.turns_dir.exists():
            turns = sorted(list(self.scribe.turns_dir.glob("turn_*")))
            if turns:
                latest_turn = turns[-1]
                history_file = latest_turn / "chat_history.json"
                if history_file.exists():
                    try:
                        from src.agents.session_log import SessionLog
                        # NOTE: must be session_log — `self.log` is Textual App's
                        # read-only logger property; assigning to it raises.
                        self.session_log = SessionLog.from_disk(history_file)
                        history_loaded = True
                    except Exception as e:
                        logger.error(f"Failed to load chat_history.json: {e}")

        # 4. Re-mount UI visually
        if history_loaded and self.session_log.events:
            panel = getattr(self, "_panel", None)
            if panel:
                panel.display = True

            from src.ui.widgets.messages import UserMessage, AgentMessage, TurnHeader, SystemMessage

            timeline = getattr(self, "_timeline", None)
            for event in self.session_log.events:
                role = event.kind
                if role == "system" or role == "notice":
                    continue

                content = event.content or ""
                timestamp = event.timestamp

                if role == "user":
                    turn_num = event.turn
                    if timeline:
                        await timeline.mount(TurnHeader(turn_number=turn_num, timestamp=timestamp))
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

            self.turn_count = self.session_log.events[-1].turn + 1
            if timeline:
                timeline.scroll_end(animate=False)
            self.update_status("Idle")
        else:
            self.update_status("Idle")
            self.info("Created new session context for older session.")
