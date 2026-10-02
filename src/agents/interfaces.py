# Citrine v0.5.0
# src/agents/interfaces.py
# Purpose: The UI boundary protocol for the ReAct agent.
#

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from src.core.schemas import ApprovalDecision



class AgentUIBridge(Protocol):
    """
    Protocol defining the UI Bridge interface that any UI front-end (e.g. Textual TUI)
    must implement to be compatible with the ReActAgent execution loop.

    Design contract: the agent layer emits *semantic events* (what happened)
    and the bridge decides *how* to render them.
    In the TUI, these method calls are non-blocking and dispatch strongly-typed
    messages to the UI event loop. The agent never orchestrates
    widget lifecycle (work groups, panels, scroll) directly.
    """

    # ── Notifications (simple text → widget) ─────────────────────────────
    def info(self, msg: str) -> None:
        ...

    def warn(self, msg: str) -> None:
        ...

    def error(self, msg: str) -> None:
        ...

    # ── Status updates ───────────────────────────────────────────────────
    def update_status(self, state: str | None = None, tps: float | None = None) -> None:
        ...

    def set_turn(self, turn_id: str, skill: str) -> None:
        ...

    def update_tool_budget(self, used: int, total: int) -> None:
        ...

    # ── Turn lifecycle (semantic) ────────────────────────────────────────
    def prepare_turn(self, turn_number: int = 0) -> None:
        """Signal the start of a new turn's work phase.

        The bridge opens whatever UI scaffolding is needed (e.g. a work
        group container). The agent does not know or care what that is.
        """
        ...

    def present_turn_response(
        self,
        content: str,
        title: str = "Agent",
        next_steps: list[str] | None = None,
        telemetry: dict | None = None,
    ) -> None:
        """Signal the end of a turn with a final response to display.

        The bridge handles all presentation concerns: closing intermediate
        work containers, mounting the response widget, scrolling, etc.
        The agent provides *what* to display, not *how*.
        """
        ...

    # ── Telemetry ────────────────────────────────────────────────────────
    def print_simple_telemetry(self, telemetry: dict) -> None:
        ...

    # ── Tool terminals ───────────────────────────────────────────────────
    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        ...

    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        ...

    def print_tool_call(
        self,
        tool_name: str,
        target: str,
        status: str = "success",
        tool_call_id: str = "",
        tps: float | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        ...

    # ── Directory tree rendering ─────────────────────────────────────────
    def print_directory_tree(self, path: str, content: str) -> None:
        ...

    # ── Streaming panels (used by StreamHandler) ─────────────────────────
    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None:
        ...

    def stream_chunk(self, chunk: str) -> None:
        ...

    def stream_finalize(self) -> None:
        ...

    # ── Crash recovery ───────────────────────────────────────────────────
    def end_work_group(self) -> None:
        """Emergency work group close — only for exception handlers.

        Normal flow uses prepare_turn / present_turn_response which manage
        work groups internally. This exists so crash-recovery paths can
        clean up a dangling work group without going through the full
        present_turn_response flow.
        """
        ...

    # ── Approval gate (Human-in-the-Loop) ────────────────────────────────
    def request_tool_approval(
        self,
        tool_call_id: str,
        tool_name: str,
        target: str,
        arguments: dict,
        diff: str | None = None,
    ) -> None:
        """Emit an approval request for a gated tool. No-op by default."""
        ...

    async def wait_for_approval(self, tool_call_id: str) -> str | ApprovalDecision:
        """Block until the user approves or rejects. Returns 'approve' or ApprovalDecision."""
        ...

