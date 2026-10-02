# Citrine v0.5.0
# tests/agents/test_hitl.py
# Purpose: Unit tests for ToolApprovalGate and is_gated_tool policy evaluation.

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.hitl import ToolApprovalGate, is_gated_tool
from src.agents.turn_budget import TurnBudget


def test_is_gated_tool_builtins():
    assert is_gated_tool("run_bash_command") is True
    assert is_gated_tool("run_python_snippet") is True
    assert is_gated_tool("multi_edit") is True
    assert is_gated_tool("write_file") is True
    assert is_gated_tool("read_file") is False
    assert is_gated_tool("grep") is False
    assert is_gated_tool("final_answer") is False


def test_is_gated_tool_mcp():
    tool_reg = MagicMock()
    tool_reg.is_mcp_tool.return_value = True
    assert is_gated_tool("custom_mcp_tool", tool_registry=tool_reg) is True

    tool_reg.is_mcp_tool.return_value = False
    assert is_gated_tool("custom_mcp_tool", tool_registry=tool_reg) is False


@pytest.mark.asyncio
async def test_tool_approval_gate_approved():
    ui = MagicMock()
    ui.wait_for_approval = AsyncMock(return_value="approve")
    gate = ToolApprovalGate(ui=ui)
    budget = TurnBudget(soft_limit=10, hard_limit=20)
    telemetry = MagicMock()

    approved, err_msg = await gate.request_and_wait_approval(
        call_id="call_123",
        tool_name="run_bash_command",
        target="git status",
        args={"command": "git status"},
        budget=budget,
        telemetry=telemetry,
    )

    assert approved is True
    assert err_msg is None
    ui.request_tool_approval.assert_called_once_with(
        "call_123", "run_bash_command", "git status", {"command": "git status"}
    )
    ui.wait_for_approval.assert_called_once_with("call_123")
    ui.update_status.assert_any_call(state="Awaiting approval: run_bash_command")
    ui.update_status.assert_any_call(state="Executing run_bash_command")


@pytest.mark.asyncio
async def test_tool_approval_gate_rejected():
    ui = MagicMock()
    ui.wait_for_approval = AsyncMock(return_value="reject")
    gate = ToolApprovalGate(ui=ui)
    budget = TurnBudget(soft_limit=10, hard_limit=20, tools_used=2)
    telemetry = MagicMock()

    decision = await gate.request_and_wait_approval(
        call_id="call_456",
        tool_name="run_bash_command",
        target="rm -rf /",
        args={"command": "rm -rf /"},
        budget=budget,
        telemetry=telemetry,
    )

    assert decision.approved is False
    assert decision.reason == "[TOOL SKIPPED] User rejected execution."
    err_msg = str(decision.reason)
    ui.stream_to_terminal.assert_called_once_with(
        "call_456", "[TOOL SKIPPED] User rejected execution."
    )
    ui.print_tool_call.assert_called_once_with(
        "run_bash_command", "rm -rf /", "error", tool_call_id="call_456"
    )
    telemetry.emit.assert_called_once_with(
        "CHAT_TOOL_CALL",
        tool_name="run_bash_command",
        target="rm -rf /",
        status="rejected",
        output_char_count=len(err_msg),
    )


@pytest.mark.asyncio
async def test_tool_approval_gate_file_edit_simulation_error():
    ui = MagicMock()
    gate = ToolApprovalGate(ui=ui)
    budget = TurnBudget(soft_limit=10, hard_limit=20)
    telemetry = MagicMock()

    with patch(
        "src.tools.builtin.file_ops.preview_file_operation",
        return_value=(None, "[ERROR] Target not found"),
    ):
        approved, err_msg = await gate.request_and_wait_approval(
            call_id="call_edit",
            tool_name="multi_edit",
            target="missing.py",
            args={"path": "missing.py"},
            budget=budget,
            telemetry=telemetry,
        )

        assert approved is False
        assert err_msg == "[ERROR] Target not found"
        # Should NOT request approval or wait when simulation fails
        ui.request_tool_approval.assert_not_called()
        ui.wait_for_approval.assert_not_called()
        ui.stream_to_terminal.assert_called_once_with(
            "call_edit", "[ERROR] Target not found"
        )
        ui.print_tool_call.assert_called_once_with(
            "multi_edit", "missing.py", "error", tool_call_id="call_edit"
        )


def test_get_tool_risk_level():
    from src.agents.hitl import get_tool_risk_level

    assert get_tool_risk_level("run_bash_command") == "high"
    assert get_tool_risk_level("run_python_snippet") == "high"
    assert get_tool_risk_level("multi_edit") == "medium"
    assert get_tool_risk_level("write_file") == "medium"
    assert get_tool_risk_level("read_file") == "low"

    mock_reg = MagicMock()
    mock_reg.is_mcp_tool.return_value = True
    assert get_tool_risk_level("mcp_custom", tool_registry=mock_reg) == "medium"


def test_approval_contracts():
    from src.agents.hitl import (
        ApprovalDecision,
        create_approval_request,
        normalize_approval_decision,
    )

    req = create_approval_request(
        call_id="call_abc",
        tool_name="run_bash_command",
        arguments={"command": "echo test"},
        target="echo test",
        diff=None,
    )
    assert req["call_id"] == "call_abc"
    assert req["tool_name"] == "run_bash_command"
    assert req["arguments"] == {"command": "echo test"}
    assert req["risk_level"] == "high"
    assert req["target"] == "echo test"
    assert req["diff"] is None

    # Test normalization from string
    d_app = normalize_approval_decision("approve")
    assert isinstance(d_app, ApprovalDecision)
    assert d_app.approved is True
    assert d_app.reason is None
    assert d_app.modified_args is None
    app_flag, app_err = d_app
    assert app_flag is True
    assert app_err is None

    d_rej = normalize_approval_decision("reject")
    assert d_rej.approved is False
    assert "[TOOL SKIPPED]" in (d_rej.reason or "")
    rej_flag, rej_err = d_rej
    assert rej_flag is False
    assert rej_err == d_rej.reason

    # Test normalization from structured dict
    d_mod = normalize_approval_decision({
        "approved": True,
        "modified_args": {"command": "echo modified"},
    })
    assert d_mod.approved is True
    assert d_mod.modified_args == {"command": "echo modified"}
    assert d_mod["approved"] is True
    assert d_mod["modified_args"] == {"command": "echo modified"}


@pytest.mark.asyncio
async def test_tool_approval_gate_structured_decision():
    from src.agents.hitl import ApprovalDecision

    ui = MagicMock()
    decision_obj = ApprovalDecision(
        approved=True,
        modified_args={"command": "git log -n 5"},
    )
    ui.wait_for_approval = AsyncMock(return_value=decision_obj)
    gate = ToolApprovalGate(ui=ui)
    budget = TurnBudget(soft_limit=10, hard_limit=20)

    decision = await gate.request_and_wait_approval(
        call_id="call_mod",
        tool_name="run_bash_command",
        target="git log",
        args={"command": "git log"},
        budget=budget,
    )

    assert decision.approved is True
    assert decision.modified_args == {"command": "git log -n 5"}
    assert gate.last_approval_request is not None
    assert gate.last_approval_request["call_id"] == "call_mod"
    assert gate.last_approval_request["risk_level"] == "high"

