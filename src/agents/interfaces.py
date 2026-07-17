# Citrine v0.2.0
# src/agents/interfaces.py
# Version: 3
# Purpose: UI boundary protocols for the ReAct agent.
#
# Owns:
#   - AgentUIBridge Protocol — the complete set of UI methods the agent
#     layer is allowed to call. Any new UI interaction must be added here
#     first, then implemented in the TUI (src/ui/bridge.py).
#   - ToolExecutionObserver Protocol — lightweight callback protocol for
#     tool execution lifecycle events. Decouples _execute_single_tool_call
#     from concrete UI; headless runs pass NullToolObserver.
#
# Does NOT own:
#   - Widget implementations or Textual internals (src/ui/).
#   - Agent logic or tool dispatch (agent_loop.py).
#   - Work group lifecycle (managed internally by the bridge).

from typing import Protocol, Optional, Any, List

class AgentUIBridge(Protocol):
    """
    Protocol defining the UI Bridge interface that any UI front-end (e.g. Textual TUI)
    must implement to be compatible with the ReActAgent execution loop.

    Design contract: the agent layer emits *semantic events* (what happened)
    and the bridge decides *how* to render them. The agent never orchestrates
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
    def update_status(self, state: Optional[str] = None, tps: Optional[float] = None) -> None:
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

    def present_turn_response(self, content: str, title: str = "Agent", next_steps: Optional[List[str]] = None) -> None:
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
    def end_work_group(self, strip_last_response: bool = True) -> None:
        """Emergency work group close — only for exception handlers.

        Normal flow uses prepare_turn / present_turn_response which manage
        work groups internally. This exists so crash-recovery paths can
        clean up a dangling work group without going through the full
        present_turn_response flow.
        """
        ...


class ToolExecutionObserver(Protocol):
    """Callback protocol for tool execution lifecycle events.

    Decouples _execute_single_tool_call from the concrete TUI, enabling:
      - UIToolObserver: wraps AgentUIBridge (the production path)
      - NullToolObserver: no-ops for headless / eval runs
      - LoggingToolObserver: file-based output for test traces

    All methods must be synchronous (agent_loop calls them inline).
    """

    def on_tool_start(self, call_id: str, tool_name: str, target: str) -> None:
        """Called before tool dispatch begins."""
        ...

    def on_tool_complete(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        status: str,
        result_text: str,
    ) -> None:
        """Called after tool dispatch completes with status='success'|'error'."""
        ...

    def on_tool_budget_update(self, used: int, limit: int) -> None:
        """Called after each tool use to update the budget display."""
        ...

    def on_tool_error(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        result_text: str,
        tools_used: int,
        tool_budget: int,
    ) -> None:
        """Called for tool-call errors that need their own terminal widget."""
        ...

    def on_tool_unlock(self, tool_name: str) -> None:
        """Called for each tool that was unlocked by this tool call."""
        ...

    def on_special_ui(
        self,
        tool_name: str,
        target: str,
        status: str,
        result: str,
        arguments_raw: Any,
        turn_id: str,
    ) -> None:
        """Called for tools that need special widget rendering (skill loader, dir tree)."""
        ...
