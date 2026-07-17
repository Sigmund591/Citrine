# Citrine v0.2.0
# src/agents/interfaces.py
# Version: 2
# Purpose: UI boundary protocols for the ReAct agent.
#
# Owns:
#   - AgentUIBridge Protocol — the complete set of UI methods the agent
#     layer is allowed to call. Any new UI interaction must be added here
#     first, then implemented in the TUI (src/ui/mixins/ui_bridge_mixin.py).
#   - ToolExecutionObserver Protocol — lightweight callback protocol for
#     tool execution lifecycle events. Decouples _execute_single_tool_call
#     from concrete UI; headless runs pass NullToolObserver.
#
# Does NOT own:
#   - Widget implementations or Textual internals (src/ui/).
#   - Agent logic or tool dispatch (agent_loop.py).

from typing import Protocol, Optional, Any, List

class AgentUIBridge(Protocol):
    """
    Protocol defining the UI Bridge interface that any UI front-end (e.g. Textual TUI)
    must implement to be compatible with the ReActAgent execution loop.
    """
    
    def info(self, msg: str) -> None:
        ...

    def warn(self, msg: str) -> None:
        ...

    def error(self, msg: str) -> None:
        ...

    def update_status(self, state: Optional[str] = None, tps: Optional[float] = None) -> None:
        ...

    def set_turn(self, turn_id: str, skill: str) -> None:
        ...

    def update_tool_budget(self, used: int, total: int) -> None:
        ...

    def begin_work_group(self, turn_number: int = 0) -> None:
        ...

    def end_work_group(self, strip_last_response: bool = True) -> None:
        ...

    def print_simple_telemetry(self, telemetry: dict) -> None:
        ...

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

    def mount_agent_response(self, content: str, title: str = "Agent", next_steps: Optional[List[str]] = None, fake_stream_chunk_size: int = 0) -> None:
        ...

    def print_directory_tree(self, path: str, content: str) -> None:
        ...

    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None:
        ...

    def stream_chunk(self, chunk: str) -> None:
        ...

    def stream_finalize(self) -> None:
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

