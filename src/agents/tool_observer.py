# Citrine v0.2.0
# src/agents/tool_observer.py
# Version: 2
# Purpose: Concrete implementations of the ToolExecutionObserver protocol.
#
# Owns:
#   - UIToolObserver: delegates to AgentUIBridge (production path).
#     Now also owns special-tool UI rendering: skill detection, directory
#     tree rendering, and error terminal creation — previously inlined
#     in agent_loop._handle_special_tool_ui / _handle_tool_ui_error.
#   - NullToolObserver: no-op implementation for headless / eval runs.
#
# Does NOT own:
#   - Protocol definition (interfaces.py).
#   - Tool dispatch or agent loop logic (agent_loop.py).

import re
from typing import Any, Optional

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

    def on_tool_error(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        result_text: str,
        tools_used: int,
        tool_budget: int,
    ) -> None:
        """Handle tool-call errors that need their own terminal widget.

        Previously inlined in agent_loop._handle_tool_ui_error. Creates a
        streaming terminal, pipes the error text, marks it as failed, and
        updates the budget display.
        """
        self._ui.create_streaming_terminal(call_id, tool_name, target)
        self._ui.stream_to_terminal(call_id, result_text)
        self._ui.print_tool_call(tool_name, target, "error")
        self._ui.update_tool_budget(tools_used + 1, tool_budget)

    def on_special_ui(
        self,
        tool_name: str,
        target: str,
        status: str,
        result: str,
        arguments_raw: Any,
        turn_id: str,
    ) -> None:
        """Render special post-tool UI: skill label updates and directory trees.

        Previously inlined in agent_loop._handle_special_tool_ui. Now the
        observer owns the detection logic and delegates rendering to the bridge.
        """
        target_clean = re.sub(r"\s*\(Lines.*?\)$", "", target)

        if status == "success":
            skill_name = self._detect_skill_name(tool_name, target_clean)
            if skill_name is not None:
                try:
                    self._ui.set_turn(turn_id, skill_name.replace("-", " ").replace("_", " ").title())
                except Exception:
                    pass

        if self._should_render_tree(tool_name, arguments_raw, status):
            self._ui.print_directory_tree(target, result)

    # ── Private helpers (moved from agent_loop.py) ───────────────────────

    @staticmethod
    def _detect_skill_name(tool_name: str, target_clean: str) -> Optional[str]:
        """Return the skill name a tool call unlocked, or None if it didn't.

        Tools always return plain strings (see docs/TOOL_SYSTEM.md), so this
        cannot read a structured field from the result — it infers the skill
        from the call site: `load_skill`'s own argument, or the `SKILL.md`
        path a `file_system_op` read targeted.
        """
        if tool_name == "load_skill":
            return target_clean
        if (
            tool_name == "file_system_op"
            and "skills/" in target_clean.replace("\\", "/")
            and target_clean.endswith("SKILL.md")
        ):
            parts = target_clean.replace("\\", "/").split("/")
            return parts[-2] if len(parts) >= 2 else "Unknown"
        return None

    @staticmethod
    def _should_render_tree(tool_name: str, arguments_raw: Any, status: str) -> bool:
        """True when a tool result should be rendered as a directory tree."""
        return (
            tool_name == "file_system_op"
            and status == "success"
            and '"action": "list"' in str(arguments_raw)
        )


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

    def on_tool_error(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        result_text: str,
        tools_used: int,
        tool_budget: int,
    ) -> None:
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
