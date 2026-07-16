# Citrine v0.1.5
# src/agents/tool_observer.py
# Version: 1
# Purpose: Concrete implementations of the ToolExecutionObserver protocol.
#
# Owns:
#   - UIToolObserver: delegates to AgentUIBridge (production path).
#   - NullToolObserver: no-op implementation for headless / eval runs.
#
# Does NOT own:
#   - Protocol definition (interfaces.py).
#   - Tool dispatch or agent loop logic (agent_loop.py).

from typing import Any

from src.agents.interfaces import AgentUIBridge


class UIToolObserver:
    """Production ToolExecutionObserver that delegates to the AgentUIBridge.

    This adapter wraps the TUI bridge, translating observer callbacks back
    into the UI calls that were previously inlined in _execute_single_tool_call.
    main.py wires this in when creating ReActAgent.
    """

    def __init__(self, ui: AgentUIBridge) -> None:
        self._ui = ui

    def on_tool_start(self, call_id: str, tool_name: str, target: str) -> None:
        self._ui.update_status(state=f"Executing {tool_name}")
        self._ui.create_streaming_terminal(call_id, tool_name, target)

    def on_tool_complete(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        status: str,
        result_text: str,
    ) -> None:
        self._ui.stream_to_terminal(call_id, result_text)
        self._ui.print_tool_call(tool_name, target, status)

    def on_tool_budget_update(self, used: int, limit: int) -> None:
        self._ui.update_tool_budget(used, limit)

    def on_tool_unlock(self, tool_name: str) -> None:
        self._ui.warn(f"Skill Unlocked Tool: {tool_name}")

    def on_special_ui(
        self,
        tool_name: str,
        target: str,
        status: str,
        result: str,
        arguments_raw: Any,
        turn_id: str,
    ) -> None:
        # Delegate to the existing _handle_special_tool_ui logic via UI bridge.
        # The bridge call is dispatched by agent_loop._handle_special_tool_ui,
        # which this observer delegates back to via the ui reference.
        # (Skill name extraction and tree rendering remain in agent_loop helpers.)
        pass  # Handled by _handle_special_tool_ui in agent_loop directly.


class NullToolObserver:
    """No-op ToolExecutionObserver for headless and eval runs.

    All methods are no-ops. Pass an instance of this to ReActAgent when
    running without a TUI (e.g. evals/run_evals.py, unit tests).
    """

    def on_tool_start(self, call_id: str, tool_name: str, target: str) -> None:
        pass

    def on_tool_complete(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        status: str,
        result_text: str,
    ) -> None:
        pass

    def on_tool_budget_update(self, used: int, limit: int) -> None:
        pass

    def on_tool_unlock(self, tool_name: str) -> None:
        pass

    def on_special_ui(
        self,
        tool_name: str,
        target: str,
        status: str,
        result: str,
        arguments_raw: Any,
        turn_id: str,
    ) -> None:
        pass
