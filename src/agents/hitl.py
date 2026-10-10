# Citrine
# src/agents/hitl.py
# Purpose: Single source of truth for Human-in-the-Loop (HITL) approval gating and contracts.
#          `ToolApprovalGate`, `is_gated_tool()`, and `get_tool_risk_level()` govern HITL gating;
#          `ApprovalRequest` and `ApprovalDecision` are the canonical contracts across UI bridges.

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.core import config
from src.core.schemas import (
    ApprovalDecision,
    ApprovalRequest,
    normalize_approval_decision,
)

if TYPE_CHECKING:
    from src.agents.interfaces import AgentUIBridge
    from src.agents.turn_budget import TurnBudget
    from src.core.telemetry import TelemetryEmitter

__all__ = [
    "BUDGET_EXEMPT_TOOLS",
    "CHAT_MODE_TOOLS",
    "FILE_EDIT_TOOLS",
    "GATED_TOOLS",
    "ApprovalDecision",
    "ApprovalRequest",
    "ToolApprovalGate",
    "create_approval_request",
    "get_tool_risk_level",
    "is_gated_tool",
    "normalize_approval_decision",
]

CHAT_MODE_TOOLS: frozenset[str] = frozenset({"final_answer", "web_search"})
BUDGET_EXEMPT_TOOLS: frozenset[str] = frozenset({"update_scratchpad", "plan"})
GATED_TOOLS: frozenset[str] = frozenset({"run_bash_command", "run_python_snippet"})
FILE_EDIT_TOOLS: frozenset[str] = frozenset({"write_file"})


def get_tool_risk_level(tool_name: str, tool_registry: Any = None) -> str:
    """Evaluate risk tier for a tool ('high', 'medium', 'low')."""
    if tool_name in GATED_TOOLS:
        return "high"
    if tool_name in FILE_EDIT_TOOLS:
        return "medium"
    if tool_registry:
        is_mcp = getattr(tool_registry, "is_mcp_tool", None)
        if callable(is_mcp) and is_mcp(tool_name) is True:
            return "medium"
    return "low"


def create_approval_request(
    call_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    target: str = "",
    diff: str | None = None,
    risk_level: str | None = None,
    tool_registry: Any = None,
) -> ApprovalRequest:
    """Factory creating a typed ApprovalRequest TypedDict payload."""
    if risk_level is None:
        risk_level = get_tool_risk_level(tool_name, tool_registry)
    return {
        "call_id": call_id,
        "tool_name": tool_name,
        "arguments": arguments,
        "risk_level": risk_level,
        "target": target,
        "diff": diff,
    }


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
        self.last_approval_request: ApprovalRequest | None = None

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
        telemetry: TelemetryEmitter | None = None,
    ) -> ApprovalDecision:
        """Request approval from the user via UI and wait for decision.

        Returns:
            ApprovalDecision:
            - If approved: ApprovalDecision(approved=True, reason=None, modified_args=None)
            - If simulation error on file edit: ApprovalDecision(approved=False, reason=sim_err)
            - If user rejected: ApprovalDecision(approved=False, reason="[TOOL SKIPPED] User rejected execution.")
        """
        diff_preview: str | None = None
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
                return ApprovalDecision(approved=False, reason=sim_err)

        self.last_approval_request = create_approval_request(
            call_id=call_id,
            tool_name=tool_name,
            arguments=args,
            target=target,
            diff=diff_preview,
            tool_registry=self.tool_registry,
        )

        kwargs = {}
        if diff_preview is not None:
            kwargs["diff"] = diff_preview

        self.ui.request_tool_approval(call_id, tool_name, target, args, **kwargs)
        self.ui.update_status(state=f"Awaiting approval: {tool_name}")

        raw_decision = await self.ui.wait_for_approval(call_id)
        decision = normalize_approval_decision(raw_decision)

        if not decision.approved:
            reject_msg = decision.reason or "[TOOL SKIPPED] User rejected execution."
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
            return decision

        self.ui.update_status(state=f"Executing {tool_name}")
        return decision

