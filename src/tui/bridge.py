# Citrine v0.5.0
# src/tui/bridge.py
# Purpose: UI Bridge Mixin — thread-safe UI update routing from the agent
#          worker thread to the Textual event loop.
#

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from textual.app import App
    BaseClass = App
else:
    BaseClass = object

from datetime import datetime

from src.tui.messages import (
    EndWorkGroup,
    MountTerminal,
    PrepareTurn,
    PrintDirectoryTree,
    PrintSimpleTelemetry,
    PrintStaticMessage,
    PrintTurnHeader,
    PrintUserMessage,
    SetTurn,
    StatusUpdate,
    StreamBegin,
    StreamChunk,
    StreamFinalize,
    SystemNotice,
    TerminalOutput,
    ToolBudgetUpdate,
    ToolCallComplete,
    TurnResponse,
)


class UIBridgeMixin(BaseClass):
    """
    Mixin for the main App that provides thread-safe UI updates for the orchestrator
    by dispatching strongly-typed messages to the Textual event loop.
    """

    # ── Work group lifecycle (private — agent layer uses prepare_turn / present_turn_response) ──

    def _begin_work_group(self, turn_number: int = 0) -> None:
        """Open a new collapsible WorkGroup for the current turn's intermediate work."""
        self.post_message(PrepareTurn(turn_number))

    def _end_work_group(self, final_content: str = "") -> None:
        """Finalize and collapse the current WorkGroup."""
        self.post_message(EndWorkGroup(final_content))

    # ── Semantic turn lifecycle (public API for the agent layer) ──────────

    def prepare_turn(self, turn_number: int = 0) -> None:
        """Signal the start of a new turn's work phase."""
        self._begin_work_group(turn_number=turn_number)

    def present_turn_response(self, content: str, title: str = "Agent", next_steps: list[str] | None = None) -> None:
        """Signal the end of a turn with a final response to display."""
        self.post_message(TurnResponse(content, title, next_steps))

    # ── Backward-compatible public aliases (for direct callers like error handling) ──

    def begin_work_group(self, turn_number: int = 0) -> None:
        self._begin_work_group(turn_number=turn_number)

    def end_work_group(self) -> None:
        self._end_work_group()

    def _mount_system_msg(self, msg: str, level: str) -> None:
        self.post_message(SystemNotice(msg, level))

    def info(self, msg: str) -> None:
        self._mount_system_msg(msg, "info")

    def error(self, msg: str) -> None:
        self._mount_system_msg(msg, "error")

    def warn(self, msg: str) -> None:
        self._mount_system_msg(msg, "warning")

    def print_debug(self, msg: str) -> None:
        self._mount_system_msg(msg, "debug")

    def print_static_message(self, content: Any) -> None:
        self.post_message(PrintStaticMessage(content))

    def print_user_message(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.post_message(PrintUserMessage(msg, ts))

    def print_turn_header(self, turn_number: int, timestamp: str) -> None:
        self.post_message(PrintTurnHeader(turn_number, timestamp))

    def stream_begin(
        self, title: str, kind: str = "agent", style: str = "accent"
    ) -> None:
        self.post_message(StreamBegin(title, kind, style))

    def stream_chunk(self, chunk: str) -> None:
        self.post_message(StreamChunk(chunk))

    def stream_finalize(self) -> None:
        self.post_message(StreamFinalize())

    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        """Mounts a new expandable terminal widget into the active work group or timeline."""
        self.post_message(MountTerminal(tool_call_id, tool_name, target))

    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        """Streams a chunk of stdout directly to the designated tool panel instance."""
        self.post_message(TerminalOutput(tool_call_id, text))

    def print_tool_call(
        self,
        tool_name: str,
        target: str,
        status: str = "success",
        tool_call_id: str = "",
    ) -> None:
        self.post_message(ToolCallComplete(tool_name, target, status, tool_call_id))

    def print_directory_tree(self, path: str, content: str) -> None:
        self.post_message(PrintDirectoryTree(path, content))

    def print_simple_telemetry(self, telemetry: dict) -> None:
        self.post_message(PrintSimpleTelemetry(telemetry))

    def status(self, msg: str):
        class _StatusContext:
            def __init__(self, ui, msg):
                self.ui = ui
                self.msg = msg
                self.prev_state = "Idle"

            def __enter__(self):
                status_bar = getattr(self.ui, "_status_bar", None)
                if status_bar:
                    self.prev_state = status_bar.state
                self.ui.post_message(StatusUpdate(state=self.msg.strip() or "Working"))
                return self

            def __exit__(self, *args):
                self.ui.post_message(StatusUpdate(state=self.prev_state))
                return False

        return _StatusContext(self, msg)

    def update_status(self, state=None, tps=None, ctx_pct=None) -> None:
        self.post_message(StatusUpdate(state, tps, ctx_pct))

    def set_turn(self, turn_id: str, skill: str) -> None:
        self.post_message(SetTurn(turn_id, skill))

    def update_tool_budget(self, used: int, total: int) -> None:
        self.post_message(ToolBudgetUpdate(used, total))

    # ── Approval gate (Human-in-the-Loop) ────────────────────────────────
    def request_tool_approval(
        self,
        tool_call_id: str,
        tool_name: str,
        target: str,
        arguments: dict,
        diff: str | None = None,
    ) -> None:
        self.info(f"Auto-approved: {tool_name}")

    async def wait_for_approval(self, tool_call_id: str) -> str:
        return "approve"
