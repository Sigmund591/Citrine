# Citrine v0.1.5
# src/agents/interfaces.py
# Purpose: Define the UI boundary interface required by the ReActAgent.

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

    def end_work_group(self) -> None:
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
        length: int,
        status: str = "success",
        budget: Optional[int] = None,
        content: str = "",
        duration_ms: Optional[int] = None,
    ) -> None:
        ...

    def mount_agent_response(self, content: str, title: str = "Agent", next_steps: Optional[List[str]] = None) -> None:
        ...

    def print_directory_tree(self, path: str, content: str) -> None:
        ...

    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None:
        ...

    def stream_chunk(self, chunk: str) -> None:
        ...

    def stream_finalize(self) -> None:
        ...
