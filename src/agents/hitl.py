# Citrine v0.3.0
# src/agents/hitl.py
# Purpose: Human-in-the-Loop (HITL) approval gating, diff preview generation,
#          and user decision resolution for tool execution.

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from src.core import config

if TYPE_CHECKING:
    from src.agents.interfaces import AgentUIBridge
    from src.agents.turn_budget import TurnBudget
    from src.core.telemetry import TelemetryEmitter

__all__ = [
    "BUDGET_EXEMPT_TOOLS",
    "CHAT_MODE_TOOLS",
    "FILE_EDIT_TOOLS",
    "GATED_TOOLS",
    "ToolApprovalGate",
    "is_gated_tool",
]

CHAT_MODE_TOOLS: frozenset[str] = frozenset({"final_answer", "web_search"})
BUDGET_EXEMPT_TOOLS: frozenset[str] = frozenset({"update_working_memory", "plan"})
GATED_TOOLS: frozenset[str] = frozenset({"run_bash_command", "run_python_snippet"})
FILE_EDIT_TOOLS: frozenset[str] = frozenset({"multi_edit", "write_file"})


def is_gated_tool(tool_name: str, tool_registry: Any = None) -> bool:
    """Check if a tool requires user approval before execution."""
    if tool_name in GATED_TOOLS:
        return True
    if tool_name in FILE_EDIT_TOOLS:
        return bool(config.get("agent.gate_file_edits", True))
    if bool(config.get("agent.gate_mcp_tools", True)):
        is_mcp = getattr(tool_registry, "is_mcp_tool", None)
        if callable(is_mcp) and is_mcp(tool_name) is True:
            return True
    return False


class ToolApprovalGate:
    """Encapsulates Human-in-the-Loop approval workflows for tool execution."""

    def __init__(self, ui: AgentUIBridge, tool_registry: Any = None):
        self.ui = ui
        self.tool_registry = tool_registry

    def is_gated(self, tool_name: str) -> bool:
        """Evaluate if the given tool requires approval under active policy."""
        return is_gated_tool(tool_name, self.tool_registry)

    async def request_and_wait_approval(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        args: dict,
        budget: TurnBudget,
        telemetry: Optional[TelemetryEmitter] = None,
    ) -> tuple[bool, Optional[str]]:
        """Request approval from the user via UI and wait for decision.

        Returns:
            (approved: bool, error_or_rejection_message: Optional[str])
            - If approved: (True, None)
            - If simulation error on file edit: (False, sim_err)
            - If user rejected: (False, "[TOOL SKIPPED] User rejected execution.")
        """
        kwargs = {}
        if tool_name in FILE_EDIT_TOOLS:
            from src.tools.builtin.file_ops import preview_file_operation

            diff_preview, sim_err = preview_file_operation(tool_name, args)
            if sim_err:
                self.ui.stream_to_terminal(call_id, sim_err)
                self.ui.print_tool_call(
                    tool_name, target, "error", tool_call_id=call_id
                )
                self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
                if telemetry:
                    telemetry.emit(
                        "CHAT_TOOL_CALL",
                        tool_name=tool_name,
                        target=target,
                        status="error",
                        output_char_count=len(sim_err),
                    )
                return False, sim_err
            if diff_preview is not None:
                kwargs["diff"] = diff_preview

        self.ui.request_tool_approval(call_id, tool_name, target, args, **kwargs)
        self.ui.update_status(state=f"Awaiting approval: {tool_name}")

        decision = await self.ui.wait_for_approval(call_id)

        if decision != "approve":
            reject_msg = "[TOOL SKIPPED] User rejected execution."
            self.ui.stream_to_terminal(call_id, reject_msg)
            self.ui.print_tool_call(tool_name, target, "error", tool_call_id=call_id)
            self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
            if telemetry:
                telemetry.emit(
                    "CHAT_TOOL_CALL",
                    tool_name=tool_name,
                    target=target,
                    status="rejected",
                    output_char_count=len(reject_msg),
                )
            return False, reject_msg

        self.ui.update_status(state=f"Executing {tool_name}")
        return True, None
