# Citrine v0.3.0
# tests/agents/test_kv_cache_invariance.py
# Purpose: Architectural invariant tests to guarantee that LLM prompt prefixes,
#          tool schemas, and historical turn messages never mutate across turns
#          or iterations, preserving local KV caches (Ollama/llama.cpp LCP).

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

import src.tools.workspace_context as wc
from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.agents.turn_bootstrap import bootstrap_turn
from src.tools.tool_executor import discover_builtin_tools, registry
from src.tools.workspace_context import WorkspaceContext


def _setup_workspace(tmp_path: Path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    session_id = "test-kv-session"
    session_dir = workspace_root / ".citrine" / "sessions" / session_id
    session_dir.mkdir(parents=True, exist_ok=True)

    wc_ctx = WorkspaceContext(workspace_root, workspace_root)
    wc_ctx.bind_session(session_id)
    wc._executor = wc_ctx

    discover_builtin_tools()

    scribe = MagicMock()
    scribe.session_id = session_id
    scribe.session_dir = session_dir
    scribe.workspace_root = workspace_root
    scribe.create_turn_context = MagicMock(side_effect=lambda tid: session_dir / "turns" / f"turn_{tid}")
    scribe.write_turn = AsyncMock()
    scribe.log_raw_request = AsyncMock()
    scribe.log_raw_response = AsyncMock()
    scribe.archive_if_large = AsyncMock(side_effect=lambda name, res, *args: res)

    return workspace_root, session_id, session_dir, scribe


@pytest.mark.asyncio
async def test_tool_schema_invariance_permanent(tmp_path: Path):
    """Under the call_tool meta-tool regime, get_litellm_tools() is 100% bit-for-bit
    identical before and after unlocking tools to protect the <tools> cache prefix."""
    _, _, _, _ = _setup_workspace(tmp_path)
    registry.clear_discovered_tools()

    # Baseline tool schemas before any skill loading (base tools only, including call_tool)
    initial_tools = registry.get_litellm_tools()
    initial_json = json.dumps(initial_tools, sort_keys=True)
    assert len(initial_tools) == 11
    tool_names = {t["function"]["name"] for t in initial_tools}
    assert "call_tool" in tool_names
    assert "read_file" in tool_names
    assert "final_answer" in tool_names
    assert "run_bash_command" not in tool_names

    # Unlock tools (simulating load_skill)
    registry.unlock_tool("run_bash_command")
    after_terminal = registry.get_litellm_tools()
    after_terminal_json = json.dumps(after_terminal, sort_keys=True)

    assert after_terminal_json == initial_json, (
        "Tool schema mutated after unlocking tool! Tool schema array must remain "
        "static to preserve the chat template's <tools> KV cache prefix."
    )

    registry.unlock_tool("list_past_sessions")
    after_recall = registry.get_litellm_tools()
    after_recall_json = json.dumps(after_recall, sort_keys=True)

    assert after_recall_json == initial_json, (
        "Tool schema mutated after unlocking session recall! Tool schemas must "
        "remain invariant in get_litellm_tools()."
    )

    registry.clear_discovered_tools()


@pytest.mark.asyncio
async def test_dynamic_tool_gating_via_call_tool(tmp_path: Path):
    """Citrine enforces progressive disclosure via the call_tool meta-tool:
    only base tools + call_tool are emitted in the API schema, and locked tools
    cannot be dispatched until unlocked via load_skill."""
    _, _, _, _ = _setup_workspace(tmp_path)
    registry.clear_discovered_tools()

    initial_tools = registry.get_litellm_tools()
    tool_names = {t["function"]["name"] for t in initial_tools}
    assert len(initial_tools) == 11
    assert "call_tool" in tool_names
    assert "read_file" in tool_names
    assert "final_answer" in tool_names
    assert "run_bash_command" not in tool_names
    assert "get_project_outline" not in tool_names

    # Locked before skill load: call_tool rejects execution
    res = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": {"command": "echo 1"}})
    assert "[TOOL ERROR] 'run_bash_command' is not yet available." in res

    # Unlocking a tool keeps get_litellm_tools() invariant while enabling dispatch
    registry.unlock_tool("run_bash_command")
    unlocked_tools = registry.get_litellm_tools()
    unlocked_names = {t["function"]["name"] for t in unlocked_tools}
    assert "run_bash_command" not in unlocked_names
    assert len(unlocked_tools) == 11

    # Now dispatch succeeds via call_tool
    res_after = await registry.dispatch("call_tool", {"name": "run_bash_command", "arguments": {"command": "echo 'gating_ok'"}})
    assert "gating_ok" in res_after

    registry.clear_discovered_tools()


@pytest.mark.asyncio
async def test_system_prompt_immutability_across_iterations(tmp_path: Path):
    """messages[0] must not mutate across ReAct iterations, even when update_working_memory is invoked."""
    _, _, session_dir, scribe = _setup_workspace(tmp_path)
    session_log = SessionLog()
    telemetry = MagicMock()


    kernel = MagicMock()
    kernel.config = {"citrine_model": "test-model"}
    ui = MagicMock()

    agent = ReActAgent(
        kernel=kernel,
        ui=ui,
        scribe=scribe,
        tool_registry=registry,
    )

    captured_requests = []

    async def fake_stream_response(kernel_request):
        captured_requests.append(kernel_request)
        if len(captured_requests) == 1:
            # Iteration 1: call update_working_memory
            tc = [
                {
                    "id": "call_wm",
                    "type": "function",
                    "function": {
                        "name": "update_working_memory",
                        "arguments": json.dumps({"content": "Iteration 1 note", "mode": "append"}),
                    },
                }
            ]
            return "Taking notes", {}, tc, "", "Taking notes"
        elif len(captured_requests) == 2:
            # Iteration 2: call update_working_memory again
            tc = [
                {
                    "id": "call_wm_2",
                    "type": "function",
                    "function": {
                        "name": "update_working_memory",
                        "arguments": json.dumps({"content": "Iteration 2 note", "mode": "append"}),
                    },
                }
            ]
            return "Taking more notes", {}, tc, "", "Taking more notes"
        else:
            # Iteration 3: conclude
            tc = [
                {
                    "id": "call_fa",
                    "type": "function",
                    "function": {
                        "name": "final_answer",
                        "arguments": json.dumps({"content": "Done."}),
                    },
                }
            ]
            return "Done", {}, tc, "", "Done"

    agent.stream_handler.stream_response = AsyncMock(side_effect=fake_stream_response)

    system_content_invariant = "Core Invariant System Instructions."
    await agent.run_loop(
        turn_id="turn-test",
        turn_dir=session_dir / "turns" / "turn_test",
        user_goal="Test KV cache stability across iterations",
        telemetry=telemetry,
        session_log=session_log,
        system_content=system_content_invariant,
    )

    assert len(captured_requests) == 3

    # messages[0] must be identical across ALL iterations
    msg0_iter1 = captured_requests[0].messages[0]["content"]
    msg0_iter2 = captured_requests[1].messages[0]["content"]
    msg0_iter3 = captured_requests[2].messages[0]["content"]

    assert msg0_iter1 == system_content_invariant
    assert msg0_iter2 == system_content_invariant
    assert msg0_iter3 == system_content_invariant
    assert "<working_memory>" not in msg0_iter2
    assert "<working_memory>" not in msg0_iter3


@pytest.mark.asyncio
async def test_system_prompt_immutability_across_turns(tmp_path: Path):
    """messages[0] must remain bit-for-bit identical across turns even as turn number,
    timestamps, and working memory files on disk change."""
    workspace_root, session_id, session_dir, scribe = _setup_workspace(tmp_path)
    session_log = SessionLog()

    # Turn 1
    session_log.append("user", "Start turn 1", "2026-09-25 10:00:00", 1)

    prompt_builder = MagicMock()
    prompt_builder.build_master_index_prompt.return_value = "Master System Prompt Invariant."

    setup1 = await bootstrap_turn(
        scribe,
        registry,
        session_log,
        prompt_builder,
        "Start turn 1",
        workspace_root=workspace_root,
        install_dir=workspace_root,
        session_id=session_id,
        active_mode="agent",
    )

    # Simulate Turn 1 completion and working memory creation
    session_log.append("assistant", "Final answer 1", "2026-09-25 10:00:05", 1)
    wm_file = session_dir / "working_memory.md"
    wm_file.write_text("Findings from turn 1: latency is network-bound", encoding="utf-8")

    # Turn 2 (15 minutes later, turn 2)
    session_log.append("user", "Start turn 2", "2026-09-25 10:15:00", 2)

    setup2 = await bootstrap_turn(
        scribe,
        registry,
        session_log,
        prompt_builder,
        "Start turn 2",
        workspace_root=workspace_root,
        install_dir=workspace_root,
        session_id=session_id,
        active_mode="agent",
    )

    # 1. System prompt in messages[0] must be bit-for-bit identical across turns
    assert setup1.system_content == setup2.system_content
    assert "<working_memory>" not in setup2.system_content

    # 2. Projected message list for Turn 2 must keep messages[0] unchanged
    req_msgs_turn2 = session_log.to_request(setup2.system_content, 65535, 8192)
    assert req_msgs_turn2[0]["content"] == setup1.system_content

    # 3. Volatile telemetry and working memory must appear strictly on Turn 2's user message
    user_turn2_msg = req_msgs_turn2[-1]
    assert user_turn2_msg["role"] == "user"
    assert "<working_memory>" in user_turn2_msg["content"]
    assert "Findings from turn 1: latency is network-bound" in user_turn2_msg["content"]
    assert "<system_notice>" in user_turn2_msg["content"]


@pytest.mark.asyncio
async def test_historical_messages_tail_only_growth(tmp_path: Path):
    """Adding new turns must preserve all previous turn message payloads bit-for-bit,
    ensuring KV cache hits for the entire history prefix."""
    _, _, _, _ = _setup_workspace(tmp_path)
    session_log = SessionLog()


    system_prompt = "Static System Prompt."

    # Turn 1
    session_log.append("user", "Task 1", "2026-09-25 10:00:00", 1)
    session_log.append("assistant", "Result 1", "2026-09-25 10:00:02", 1)
    msgs_turn1 = session_log.to_request(system_prompt, 65535, 8192)

    # Turn 2
    session_log.append("user", "Task 2", "2026-09-25 10:01:00", 2)
    session_log.append("assistant", "Result 2", "2026-09-25 10:01:03", 2)
    msgs_turn2 = session_log.to_request(system_prompt, 65535, 8192)

    # Length of Turn 2 must strictly contain Turn 1 prefix
    assert len(msgs_turn2) == len(msgs_turn1) + 2

    # Every message up to len(msgs_turn1) must match bit-for-bit
    for idx in range(len(msgs_turn1)):
        assert msgs_turn1[idx]["role"] == msgs_turn2[idx]["role"]
        assert msgs_turn1[idx]["content"] == msgs_turn2[idx]["content"]
        assert msgs_turn1[idx].get("tool_calls") == msgs_turn2[idx].get("tool_calls")
