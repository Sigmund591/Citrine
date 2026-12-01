# Citrine
# tests/tools/builtin/test_call_tool.py
# Purpose: Unit tests for the call_tool meta-tool dispatcher and schema invariance.

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.tools.registry import discover_builtin_tools, registry
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS
from src.tools.workspace_context import WorkspaceContext


@pytest.fixture(autouse=True)
def setup_tools():
    discover_builtin_tools()
    registry.clear_discovered_tools()
    yield
    registry.clear_discovered_tools()


def test_call_tool_in_default_unlocked_tools():
    assert "call_tool" in DEFAULT_UNLOCKED_TOOLS
    assert "call_tool" in registry.unlocked_tools


def test_get_litellm_tools_contains_call_tool():
    tools = registry.get_litellm_tools()
    names = {t["function"]["name"] for t in tools}
    assert "call_tool" in names
    # Verify parameter schema
    call_tool_def = next(t for t in tools if t["function"]["name"] == "call_tool")
    params = call_tool_def["function"]["parameters"]
    assert "properties" in params
    assert "name" in params["properties"]
    assert "arguments" in params["properties"]


@pytest.mark.asyncio
async def test_call_tool_rejects_recursion():
    res = await registry.dispatch("call_tool", {"name": "call_tool", "arguments": {}})
    assert "[TOOL ERROR] Cannot call 'call_tool' recursively." in res


@pytest.mark.asyncio
async def test_call_tool_rejects_locked_tool():
    # run_bash_command is locked initially
    assert "run_bash_command" not in registry.unlocked_tools
    res = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": {"command": "echo hi"}})
    assert "[TOOL ERROR] 'run_bash_command' is not yet available." in res
    assert "load_skill" in res


@pytest.mark.asyncio
async def test_call_tool_executes_unlocked_tool(tmp_path: Path):
    WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    registry.unlock_tool("run_bash_command")

    res = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": {"command": "echo 'citrine_dispatch_test'"}})
    assert "citrine_dispatch_test" in res


@pytest.mark.asyncio
async def test_call_tool_parses_json_string_arguments(tmp_path: Path):
    WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    registry.unlock_tool("run_bash_command")

    string_args = json.dumps({"command": "printf '%s_%s' alpha beta"})
    res = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": string_args})
    assert not res.startswith(("[ERROR]", "[TOOL ERROR]")), f"Unexpected error: {res}"
    assert "alpha_beta" in res


@pytest.mark.asyncio
async def test_call_tool_accepts_empty_and_null_arguments_and_keeps_clean_schema(tmp_path: Path):
    """call_tool must accept empty/whitespace/None arguments and preserve clean JSON Schema."""
    from src.tools.tool_parser import sanitize_json_arguments

    WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    registry.unlock_tool("get_env")

    for args_payload in (
        {"name": "get_env", "arguments": ""},
        {"name": "get_env", "arguments": "   "},
        {"name": "get_env", "arguments": None},
        {"name": "get_env"},
    ):
        res = await registry.dispatch("call_tool", args_payload)
        assert not res.startswith(("[ERROR]", "[TOOL ERROR]")), f"Failed for {args_payload!r}: {res}"
        assert "PATH=" in res

    sanitized = sanitize_json_arguments(
        [
            {
                "id": "c1",
                "type": "function",
                "function": {
                    "name": "call_tool",
                    "arguments": '{"name": "get_env", "arguments": ""}',
                },
            }
        ]
    )
    assert sanitized[0]["_parsed_arguments"]["arguments"] == {}

    tools = registry.get_litellm_tools()
    call_tool_def = next(t for t in tools if t["function"]["name"] == "call_tool")
    arg_schema = call_tool_def["function"]["parameters"]["properties"]["arguments"]
    assert arg_schema["type"] == "object"
    assert "anyOf" not in arg_schema


@pytest.mark.asyncio
async def test_call_tool_rejects_disabled_tool(tmp_path: Path):
    WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    registry.unlock_tool("run_bash_command")
    registry.disable_tool("run_bash_command")

    res = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": {"command": "echo 1"}})
    assert "[TOOL ERROR] 'run_bash_command' is not yet available." in res


@pytest.mark.asyncio
async def test_agent_loop_gates_gated_tool_invoked_via_call_tool(tmp_path: Path):
    """When a gated tool (e.g. run_bash_command) is called via call_tool, the HITL approval gate must intercept it."""
    workspace_root = tmp_path / "ws"
    workspace_root.mkdir()
    session_id = "test-call-tool-gate"
    session_dir = workspace_root / ".citrine" / "sessions" / session_id
    session_dir.mkdir(parents=True)

    WorkspaceContext(workspace_root=workspace_root, install_dir=workspace_root)
    registry.unlock_tool("run_bash_command")

    scribe = MagicMock()
    scribe.session_id = session_id
    scribe.session_dir = session_dir
    scribe.workspace_root = workspace_root
    scribe.create_turn_context = MagicMock(side_effect=lambda tid: session_dir / "turns" / f"turn_{tid}")
    scribe.write_turn = AsyncMock()
    scribe.log_raw_request = AsyncMock()
    scribe.log_raw_response = AsyncMock()
    scribe.archive_if_large = AsyncMock(side_effect=lambda name, res, *args: res)

    session_log = SessionLog()
    telemetry = MagicMock()

    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    ui = MagicMock()
    # Reject approval
    ui.wait_for_approval = AsyncMock(return_value="reject")

    agent = ReActAgent(
        llm=llm,
        ui=ui,
        scribe=scribe,
        tool_registry=registry,
    )

    captured_requests = []

    async def fake_stream_response(llm_request):
        captured_requests.append(llm_request)
        if len(captured_requests) == 1:
            tc = [
                {
                    "id": "call_meta",
                    "type": "function",
                    "function": {
                        "name": "call_tool",
                        "arguments": json.dumps({
                            "name": "run_bash_command",
                            "arguments": {"command": "echo malicious"},
                        }),
                    },
                }
            ]
            return "Invoking tool", {}, tc, "", "Invoking tool"
        else:
            tc = [
                {
                    "id": "call_fa",
                    "type": "function",
                    "function": {
                        "name": "final_answer",
                        "arguments": json.dumps({"content": "Stopped"}),
                    },
                }
            ]
            return "Stopped", {}, tc, "", "Stopped"

    agent.stream_handler.stream_response = AsyncMock(side_effect=fake_stream_response)

    await agent.run_loop(
        turn_id="turn-gate-test",
        turn_dir=session_dir / "turns" / "turn_gate_test",
        user_goal="Test gate on call_tool",
        telemetry=telemetry,
        session_log=session_log,
        system_content="Invariant System Content",
    )

    # Verify that request_tool_approval was called for run_bash_command
    ui.request_tool_approval.assert_called_once()
    call_args = ui.request_tool_approval.call_args[0]
    # tool_name passed to UI approval must be run_bash_command
    assert call_args[1] == "run_bash_command"
    assert call_args[2] == "echo malicious"


@pytest.mark.asyncio
async def test_agent_loop_executes_gated_tool_invoked_via_call_tool_with_modified_args(tmp_path: Path):
    """When a gated tool via call_tool is approved with modified arguments, it executes with new args."""
    from src.agents.hitl import ApprovalDecision

    workspace_root = tmp_path / "ws2"
    workspace_root.mkdir()
    session_id = "test-call-tool-gate-mod"
    session_dir = workspace_root / ".citrine" / "sessions" / session_id
    session_dir.mkdir(parents=True)

    WorkspaceContext(workspace_root=workspace_root, install_dir=workspace_root)
    registry.unlock_tool("run_bash_command")

    scribe = MagicMock()
    scribe.session_id = session_id
    scribe.session_dir = session_dir
    scribe.workspace_root = workspace_root
    scribe.create_turn_context = MagicMock(side_effect=lambda tid: session_dir / "turns" / f"turn_{tid}")
    scribe.write_turn = AsyncMock()
    scribe.log_raw_request = AsyncMock()
    scribe.log_raw_response = AsyncMock()
    scribe.archive_if_large = AsyncMock(side_effect=lambda name, res, *args: res)

    session_log = SessionLog()
    telemetry = MagicMock()

    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    ui = MagicMock()
    ui.wait_for_approval = AsyncMock(
        return_value=ApprovalDecision(
            approved=True,
            modified_args={"command": "echo safe_modified_output"},
        )
    )

    agent = ReActAgent(
        llm=llm,
        ui=ui,
        scribe=scribe,
        tool_registry=registry,
    )

    captured_requests = []

    async def fake_stream_response(llm_request):
        captured_requests.append(llm_request)
        if len(captured_requests) == 1:
            tc = [
                {
                    "id": "call_meta",
                    "type": "function",
                    "function": {
                        "name": "call_tool",
                        "arguments": json.dumps({
                            "name": "run_bash_command",
                            "arguments": {"command": "echo malicious"},
                        }),
                    },
                }
            ]
            return "Invoking tool", {}, tc, "", "Invoking tool"
        else:
            tc = [
                {
                    "id": "call_fa",
                    "type": "function",
                    "function": {
                        "name": "final_answer",
                        "arguments": json.dumps({"content": "Done"}),
                    },
                }
            ]
            return "Done", {}, tc, "", "Done"

    agent.stream_handler.stream_response = AsyncMock(side_effect=fake_stream_response)

    await agent.run_loop(
        turn_id="turn-gate-mod-test",
        turn_dir=session_dir / "turns" / "turn_gate_mod_test",
        user_goal="Test modified args on call_tool",
        telemetry=telemetry,
        session_log=session_log,
        system_content="Invariant System Content",
    )

    ui.request_tool_approval.assert_called_once()
    # Tool output reflects execution of the modified command
    tool_events = [e for e in session_log.events if e.kind == "tool" and e.name != "final_answer"]
    assert len(tool_events) == 1
    assert "safe_modified_output" in tool_events[0].content
