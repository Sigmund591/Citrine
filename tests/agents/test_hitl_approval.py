# Citrine v0.5.0
# tests/agents/test_hitl_approval.py
# Purpose: Verify Human-in-the-Loop approval gate in ReActAgent loop.

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.agents.stagnation import StagnationDetector
from src.agents.turn_budget import TurnBudget
from src.core.schemas import ToolCall

TS = "2026-09-16 12:00:00"


def _make_agent():
    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    ui = MagicMock()
    ui.wait_for_approval = AsyncMock()
    scribe = MagicMock()
    scribe.archive_if_large = AsyncMock(side_effect=lambda name, result, *_: result)
    tool_registry = MagicMock()
    tool_registry.is_mcp_tool.return_value = False
    agent = ReActAgent(
        llm=llm,
        ui=ui,
        scribe=scribe,
        tool_registry=tool_registry,
    )
    return agent, ui, tool_registry


@pytest.mark.asyncio
async def test_gated_tool_approved_executes_normally():
    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = "approve"
    tool_registry.dispatch.return_value = "total 12\nfile1.txt\nfile2.txt"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_bash_1",
            "type": "function",
            "function": {
                "name": "run_bash_command",
                "arguments": json.dumps({"command": "ls -la"}),
            },
        }
    ]

    is_final_answer, budget_blown, any_errors = await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # 1. Approval was requested on UI bridge
    ui.request_tool_approval.assert_called_once_with(
        "call_bash_1", "run_bash_command", "ls -la", {"command": "ls -la"}
    )
    ui.wait_for_approval.assert_called_once_with("call_bash_1")

    # 2. Tool was dispatched with the already-parsed args dict (arguments are
    # parsed exactly once per dispatch, not re-parsed at each consumer)
    tool_registry.dispatch.assert_called_once_with(
        "run_bash_command", {"command": "ls -la"}
    )

    # 3. Output was written to session_log
    assert any_errors is False
    assert is_final_answer is False
    assert len(session_log.events) == 2
    assert session_log.events[0].kind == "assistant"
    tool_event = session_log.events[1]
    assert tool_event.kind == "tool"
    assert tool_event.name == "run_bash_command"
    assert tool_event.tool_call_id == "call_bash_1"
    assert "file1.txt" in tool_event.content


@pytest.mark.asyncio
async def test_gated_tool_rejected_skips_execution():
    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = "reject"

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_bash_2",
            "type": "function",
            "function": {
                "name": "run_bash_command",
                "arguments": json.dumps({"command": "rm -rf /tmp/important"}),
            },
        }
    ]

    is_final_answer, budget_blown, any_errors = await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # 1. Approval requested
    ui.request_tool_approval.assert_called_once_with(
        "call_bash_2", "run_bash_command", "rm -rf /tmp/important", {"command": "rm -rf /tmp/important"}
    )

    # 2. Tool was NEVER dispatched
    tool_registry.dispatch.assert_not_called()

    # 3. Marked as error/skipped in UI
    ui.print_tool_call.assert_called_with("run_bash_command", "rm -rf /tmp/important", "error", tool_call_id="call_bash_2")

    # 4. Session log contains skipped tool reply so OpenAI tool invariants are preserved
    assert len(session_log.events) == 2
    assert session_log.events[0].kind == "assistant"
    tool_event = session_log.events[1]
    assert tool_event.kind == "tool"
    assert tool_event.name == "run_bash_command"
    assert tool_event.tool_call_id == "call_bash_2"
    assert "[TOOL SKIPPED] User rejected execution." in tool_event.content
    assert any_errors is True


@pytest.mark.asyncio
async def test_nongated_tool_executes_without_approval():
    agent, ui, tool_registry = _make_agent()
    tool_registry.dispatch.return_value = "file content"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_read_1",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": json.dumps({"file_path": "README.md"}),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # Approval NOT called for read_file
    ui.request_tool_approval.assert_not_called()
    ui.wait_for_approval.assert_not_called()

    # Tool executed directly with the already-parsed args dict
    tool_registry.dispatch.assert_called_once_with(
        "read_file", {"file_path": "README.md"}
    )


@pytest.mark.asyncio
async def test_python_snippet_gated_and_approved():
    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = "approve"
    tool_registry.dispatch.return_value = "42"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_py_1",
            "type": "function",
            "function": {
                "name": "run_python_snippet",
                "arguments": json.dumps({"code": "print(42)"}),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    ui.request_tool_approval.assert_called_once_with(
        "call_py_1", "run_python_snippet", "print(42)", {"code": "print(42)"}
    )
    tool_registry.dispatch.assert_called_once_with(
        "run_python_snippet", {"code": "print(42)"}
    )


@pytest.mark.asyncio
async def test_file_edit_gated_and_approved(tmp_path):
    from src.tools.workspace_context import WorkspaceContext

    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    _ctx = WorkspaceContext(tmp_path, tmp_path)

    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = "approve"
    tool_registry.dispatch.return_value = "[SYSTEM SUCCESS] Applied 1 edit(s) to hello.py"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    args = {
        "path": "hello.py",
        "edits": [{"old_str": "return 'world'", "new_str": "return 'citrine'"}],
    }
    tool_calls: list[ToolCall] = [
        {
            "id": "call_edit_1",
            "type": "function",
            "function": {
                "name": "multi_edit",
                "arguments": json.dumps(args),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # 1. Approval requested with diff preview attached
    assert ui.request_tool_approval.call_count == 1
    call_args, call_kwargs = ui.request_tool_approval.call_args
    assert call_args[0] == "call_edit_1"
    assert call_args[1] == "multi_edit"
    assert call_args[2] == "hello.py"
    assert "diff" in call_kwargs
    assert "-    return 'world'" in call_kwargs["diff"]
    assert "+    return 'citrine'" in call_kwargs["diff"]

    # 2. Dispatched upon approval
    tool_registry.dispatch.assert_called_once_with("multi_edit", args)


@pytest.mark.asyncio
async def test_file_edit_gated_and_rejected(tmp_path):
    from src.tools.workspace_context import WorkspaceContext

    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    _ctx = WorkspaceContext(tmp_path, tmp_path)

    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = "reject"

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    args = {
        "path": "hello.py",
        "edits": [{"old_str": "return 'world'", "new_str": "return 'citrine'"}],
    }
    tool_calls: list[ToolCall] = [
        {
            "id": "call_edit_2",
            "type": "function",
            "function": {
                "name": "multi_edit",
                "arguments": json.dumps(args),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # Tool registry should not be dispatched
    tool_registry.dispatch.assert_not_called()
    assert "[TOOL SKIPPED] User rejected execution." in session_log.events[1].content


@pytest.mark.asyncio
async def test_file_edit_simulation_error_aborts_without_approval(tmp_path):
    from src.tools.workspace_context import WorkspaceContext

    test_file = tmp_path / "hello.py"
    test_file.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    _ctx = WorkspaceContext(tmp_path, tmp_path)

    agent, ui, tool_registry = _make_agent()

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    args = {
        "path": "hello.py",
        "edits": [{"old_str": "nonexistent code", "new_str": "replacement"}],
    }
    tool_calls: list[ToolCall] = [
        {
            "id": "call_edit_err",
            "type": "function",
            "function": {
                "name": "multi_edit",
                "arguments": json.dumps(args),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # Approval should NOT be requested if simulation fails
    ui.request_tool_approval.assert_not_called()
    tool_registry.dispatch.assert_not_called()
    assert "[ERROR]" in session_log.events[1].content


@pytest.mark.asyncio
async def test_mcp_tool_requires_approval_and_dispatches_when_approved():
    agent, ui, tool_registry = _make_agent()
    tool_registry.is_mcp_tool.return_value = True
    ui.wait_for_approval.return_value = "approve"
    tool_registry.dispatch.return_value = "MCP tool output"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_mcp_1",
            "type": "function",
            "function": {
                "name": "external_mcp_shell",
                "arguments": json.dumps({"cmd": "whoami"}),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # 1. Approval was requested and waited on
    ui.request_tool_approval.assert_called_once_with(
        "call_mcp_1", "external_mcp_shell", "", {"cmd": "whoami"}
    )
    ui.wait_for_approval.assert_called_once_with("call_mcp_1")

    # 2. Tool was dispatched upon approval
    tool_registry.dispatch.assert_called_once_with(
        "external_mcp_shell", {"cmd": "whoami"}
    )
    assert session_log.events[1].content == "MCP tool output"


@pytest.mark.asyncio
async def test_mcp_tool_rejected_skips_execution():
    agent, ui, tool_registry = _make_agent()
    tool_registry.is_mcp_tool.return_value = True
    ui.wait_for_approval.return_value = "reject"

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_mcp_2",
            "type": "function",
            "function": {
                "name": "external_mcp_destructive",
                "arguments": json.dumps({"target": "/dev/sda"}),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    ui.request_tool_approval.assert_called_once_with(
        "call_mcp_2", "external_mcp_destructive", "", {"target": "/dev/sda"}
    )
    tool_registry.dispatch.assert_not_called()
    assert "[TOOL SKIPPED] User rejected execution." in session_log.events[1].content


def test_tool_registry_is_mcp_tool():
    from src.tools.registry import ToolRegistry

    reg = ToolRegistry("Test Registry")
    provider = MagicMock()
    provider.tool_names = {"mcp_read", "mcp_write"}
    reg._mcp_providers.append(provider)

    assert reg.is_mcp_tool("mcp_read") is True
    assert reg.is_mcp_tool("mcp_write") is True
    assert reg.is_mcp_tool("nonexistent_tool") is False


@pytest.mark.asyncio
async def test_gated_tool_approved_with_modified_args():
    from src.agents.hitl import ApprovalDecision

    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = ApprovalDecision(
        approved=True,
        modified_args={"command": "ls -l /home"},
    )
    tool_registry.dispatch.return_value = "total 4\nuser_dir"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_bash_mod",
            "type": "function",
            "function": {
                "name": "run_bash_command",
                "arguments": json.dumps({"command": "ls /root"}),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # Tool was dispatched with the MODIFIED arguments
    tool_registry.dispatch.assert_called_once_with(
        "run_bash_command", {"command": "ls -l /home"}
    )
    assert len(session_log.events) == 2
    assert "user_dir" in session_log.events[1].content
    assert session_log.events[0].tool_calls is not None
    persisted_args = json.loads(
        session_log.events[0].tool_calls[0]["function"]["arguments"]
    )
    assert persisted_args == {"command": "ls -l /home"}


@pytest.mark.asyncio
async def test_gated_tool_invoked_via_call_tool_approved_with_modified_args():
    from src.agents.hitl import ApprovalDecision

    agent, ui, tool_registry = _make_agent()
    ui.wait_for_approval.return_value = ApprovalDecision(
        approved=True,
        modified_args={"command": "ls -l /home"},
    )
    tool_registry.dispatch.return_value = "total 4\nuser_dir"
    tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls: list[ToolCall] = [
        {
            "id": "call_meta_mod",
            "type": "function",
            "function": {
                "name": "call_tool",
                "arguments": json.dumps({
                    "name": "run_bash_command",
                    "arguments": {"command": "ls /root"},
                }),
            },
        }
    ]

    await agent._dispatch_tool_calls(
        session_log=session_log,
        tool_calls=tool_calls,
        clean_text="",
        budget=budget,
        stagnation=stagnation,
        iteration=0,
        timestamp=TS,
        current_turn=1,
        turn_id="turn-1",
    )

    # call_tool was dispatched with the re-wrapped MODIFIED arguments
    tool_registry.dispatch.assert_called_once_with(
        "call_tool",
        {
            "name": "run_bash_command",
            "arguments": {"command": "ls -l /home"},
        },
    )
    assert len(session_log.events) == 2
    assert "user_dir" in session_log.events[1].content
    assert session_log.events[0].tool_calls is not None
    persisted_args = json.loads(
        session_log.events[0].tool_calls[0]["function"]["arguments"]
    )
    assert persisted_args == {
        "name": "run_bash_command",
        "arguments": {"command": "ls -l /home"},
    }



