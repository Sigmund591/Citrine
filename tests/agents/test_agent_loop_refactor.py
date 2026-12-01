# Citrine
# tests/agents/test_agent_loop_refactor.py
# Purpose: Regression tests for agent loop error finalization, hot path imports,
#          UI budget synchronization, and mid-batch final_answer precedence.

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.agents.stagnation import StagnationDetector
from src.agents.tool_target import resolve_target
from src.agents.turn_budget import TurnBudget

TS = "2026-09-05 00:00:00"


def _make_agent() -> Any:
    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    ui = MagicMock()
    scribe = MagicMock()
    scribe.session_id = "test-session"
    scribe.write_turn = AsyncMock()
    scribe.log_raw_request = AsyncMock()
    tool_registry = MagicMock()
    return ReActAgent(
        llm=llm,
        ui=ui,
        scribe=scribe,
        tool_registry=tool_registry,
    )


@pytest.mark.asyncio
async def test_final_answer_honored_when_budget_exhausted():
    """final_answer must be honored even if budget.is_exhausted(iteration) is True."""
    agent = _make_agent()
    session_log = SessionLog()
    budget = TurnBudget(soft_limit=1, hard_limit=1)
    budget.force_exhaust()  # hard limit reached
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_exhausted",
            "type": "function",
            "function": {"name": "read_file", "arguments": "{}"},
        },
        {
            "id": "call_fa",
            "type": "function",
            "function": {
                "name": "final_answer",
                "arguments": json.dumps({"content": "Terminal answer delivered."}),
            },
        },
    ]

    # Dispatch tool calls on iteration 0 where budget is exhausted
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

    # First tool aborted due to exhausted budget
    tool_events = [e for e in session_log.events if e.kind == "tool"]
    assert len(tool_events) == 2
    assert "[TOOL ERROR] Absolute tool budget exceeded" in tool_events[0].content
    assert tool_events[0].name == "read_file"

    # Second tool (final_answer) was processed and delivered, NOT aborted!
    assert tool_events[1].name == "final_answer"
    assert is_final_answer is True

    assert session_log.last_response_text() == "Terminal answer delivered."
    assert [e for e in session_log.events if e.kind == "assistant" and e.content] == []


@pytest.mark.asyncio
async def test_execute_turn_single_write_turn_on_exception():
    """execute_turn must invoke scribe.write_turn exactly once even when run_loop raises an unhandled error."""
    agent = _make_agent()
    session_log = SessionLog()
    prompt_builder = MagicMock()

    with patch("src.agents.agent_loop.bootstrap_turn") as mock_bootstrap:
        setup_mock = MagicMock()
        setup_mock.turn_id = "test-turn-id"
        setup_mock.turn_dir = Path("/tmp/citrine_test_turn")
        setup_mock.system_content = "system"
        mock_bootstrap.return_value = setup_mock

        # Make run_loop crash
        agent.run_loop = AsyncMock(side_effect=RuntimeError("Simulated loop crash"))

        with patch("src.agents.agent_loop.TelemetryEmitter") as mock_telemetry_cls:
            mock_telemetry = MagicMock()
            mock_telemetry_cls.return_value = mock_telemetry

            with pytest.raises(RuntimeError, match="Simulated loop crash"):
                await agent.execute_turn(
                    session_log=session_log,
                    prompt_builder=prompt_builder,
                    turn_count=1,
                    workspace_root=Path("/tmp"),
                    install_dir=Path("/tmp"),
                )

            # write_turn called exactly once in finally block even when run_loop raises
            assert agent.scribe.write_turn.call_count == 1
            mock_telemetry.emit.assert_any_call("TURN_END")


@pytest.mark.asyncio
async def test_run_loop_internal_exception_single_write_turn():
    """When an unhandled exception occurs inside run_loop, it recovers gracefully and write_turn is called once."""
    agent = _make_agent()
    session_log = SessionLog()
    prompt_builder = MagicMock()

    with patch("src.agents.agent_loop.bootstrap_turn") as mock_bootstrap:
        setup_mock = MagicMock()
        setup_mock.turn_id = "test-turn-id"
        setup_mock.turn_dir = Path("/tmp/citrine_test_turn")
        setup_mock.system_content = "system"
        mock_bootstrap.return_value = setup_mock

        # Make streaming crash inside run_loop
        agent.stream_handler.stream_response = AsyncMock(side_effect=RuntimeError("Stream failure"))

        with patch("src.agents.agent_loop.TelemetryEmitter") as mock_telemetry_cls:
            mock_telemetry = MagicMock()
            mock_telemetry_cls.return_value = mock_telemetry

            await agent.execute_turn(
                session_log=session_log,
                prompt_builder=prompt_builder,
                turn_count=1,
                workspace_root=Path("/tmp"),
                install_dir=Path("/tmp"),
            )

            # run_loop handled crash recovery, emitted AGENT_LOOP_ERROR, and write_turn was called once
            mock_telemetry.emit.assert_any_call("AGENT_LOOP_ERROR", error="Stream failure")
            assert agent.scribe.write_turn.call_count == 1
            mock_telemetry.emit.assert_any_call("TURN_END")


@pytest.mark.asyncio
async def test_render_tool_error_budget_synchronization():
    """_render_tool_error passes the already-incremented budget.tools_used to the UI."""
    agent = _make_agent()
    session_log = SessionLog()
    budget = TurnBudget(soft_limit=15, hard_limit=30, tools_used=3)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "err_call_1",
            "type": "function",
            "function": {"name": "bad_json_tool", "arguments": "{malformed"},
            "_citrine_error": "Malformed JSON",
        }
    ]

    _, _, any_errors = await agent._dispatch_tool_calls(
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

    assert any_errors is True
    # budget.tools_used was incremented from 3 to 4
    assert budget.tools_used == 4
    # The UI was notified with (4, 15), matching budget.tools_used exactly
    agent.ui.update_tool_budget.assert_called_with(4, 15)


def test_resolve_target_tools():
    # read_file Entire file
    assert resolve_target({"path": "src/main.py"}, tool_name="read_file") == "src/main.py (Entire File)"
    # read_file Sliced lines
    assert resolve_target({"path": "src/main.py", "start_line": 10, "end_line": 25}, tool_name="read_file") == "src/main.py (Lines 10→25)"
    # read_file Only start line
    assert resolve_target({"path": "src/main.py", "start_line": 10}, tool_name="read_file") == "src/main.py (Lines 10→?)"
    # list_past_sessions
    assert resolve_target({"limit": 5}, tool_name="list_past_sessions") == "limit 5"
    # read_past_session offset
    assert resolve_target({"offset": 2}, tool_name="read_past_session") == "offset 2"
    # read_past_session session_id
    assert resolve_target({"session_id": "sess_123"}, tool_name="read_past_session") == "session sess_123"
    # search_past_sessions
    assert resolve_target({"query": "clock logic"}, tool_name="search_past_sessions") == "'clock logic'"
    # user profile tools
    assert resolve_target({"action": "add", "fact": "prefers dark mode"}, tool_name="manage_user_profile") == "add 'prefers dark mode'"
    assert resolve_target({"action": "replace", "old_text": "dark mode", "new_fact": "high contrast"}, tool_name="manage_user_profile") == "replace 'dark mode' → 'high contrast'"
    assert resolve_target({"action": "remove", "old_text": "prefers tabs"}, tool_name="manage_user_profile") == "remove 'prefers tabs'"
    # grep
    assert resolve_target({"pattern": "def run", "path": "src/"}, tool_name="grep") == "'def run' in src/"


@pytest.mark.asyncio
async def test_persisted_tool_calls_keep_string_arguments_no_internal_leak():
    """The tool_calls persisted to session_log (replayed to the LLM as
    conversation history on the next turn) must keep `function.arguments`
    as a JSON string and must never carry internal-only markers like
    `_parsed_arguments` / `_citrine_error` — the OpenAI-style tool-calling
    schema litellm normalizes every provider to doesn't tolerate unknown
    keys or a non-string `arguments` field there.

    sanitize_json_arguments() parses arguments once into `_parsed_arguments`
    for internal dispatch use, but _dispatch_tool_calls must persist a
    wire-clean copy, not the enriched one it iterates over.
    """
    agent = _make_agent()
    agent.scribe.archive_if_large = AsyncMock(side_effect=lambda name, result, *_: result)
    agent.tool_registry.dispatch = AsyncMock(return_value="ok")
    agent.tool_registry.drain_unlock_events.return_value = []

    session_log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "read_file", "arguments": json.dumps({"path": "README.md"})},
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

    # dispatch() itself gets the pre-parsed dict (SSOT working)
    agent.tool_registry.dispatch.assert_called_once_with("read_file", {"path": "README.md"})

    # What actually gets persisted (and replayed to the LLM) stays clean
    assistant_event = session_log.events[0]
    assert assistant_event.tool_calls is not None
    persisted_tc = assistant_event.tool_calls[0]
    assert isinstance(persisted_tc["function"]["arguments"], str)
    assert json.loads(persisted_tc["function"]["arguments"]) == {"path": "README.md"}
    assert "_parsed_arguments" not in persisted_tc
    assert "_citrine_error" not in persisted_tc

    # And the full request projection sent to litellm has no leaked keys either
    request = session_log.to_request("sys", 8192, 2048)
    for msg in request:
        for tc in msg.get("tool_calls") or []:
            assert isinstance(tc["function"]["arguments"], str)
            assert not any(k.startswith("_") for k in tc)


def test_react_agent_set_model_synchronizes_limits():
    """Verify ReActAgent.set_model updates citrine_model and token limits from llm.config."""
    agent = _make_agent()
    agent.stream_handler = MagicMock()
    agent.dispatcher = MagicMock()

    agent.llm.config = {"context_window": 32768, "max_output_tokens": 8192}
    agent.set_model("new-model")
    assert agent.citrine_model == "new-model"
    assert agent.stream_handler.citrine_model == "new-model"
    assert agent.dispatcher.citrine_model == "new-model"
    assert agent.context_window == 32768
    assert agent.max_output_tokens == 8192


@pytest.mark.asyncio
async def test_parallel_batch_crossing_hard_limit_runs_finalization_and_closes_work_group():
    """Mid-batch hard_limit exhaustion must still run a tools=None finalization pass."""
    agent = _make_agent()
    agent.scribe.log_raw_response = AsyncMock()
    agent.scribe.archive_if_large = AsyncMock(side_effect=lambda name, result, *_: result)
    agent.tool_registry.is_baseline_or_unlocked.return_value = True
    agent.tool_registry.execute = AsyncMock(return_value="ok")
    agent.tool_registry.dispatch = AsyncMock(return_value="ok")
    agent.tool_registry.drain_unlock_events.return_value = []
    agent.tool_registry.get_litellm_tools.return_value = [
        {"type": "function", "function": {"name": "grep"}}
    ]

    agent.stream_handler = MagicMock()
    agent.stream_handler.stream_response = AsyncMock(
        side_effect=[
            (
                "",
                {"tps": 10.0, "finish_reason": "tool_calls"},
                [{"id": "c1", "type": "function", "function": {"name": "grep", "arguments": '{"pattern":"a"}'}}],
                "",
                "",
            ),
            (
                "",
                {"tps": 10.0, "finish_reason": "tool_calls"},
                [
                    {"id": "c2", "type": "function", "function": {"name": "grep", "arguments": '{"pattern":"b"}'}},
                    {"id": "c3", "type": "function", "function": {"name": "grep", "arguments": '{"pattern":"c"}'}},
                ],
                "",
                "",
            ),
            (
                "Final synthesized answer.",
                {"tps": 12.0, "finish_reason": "stop"},
                None,
                "",
                "Final synthesized answer.",
            ),
        ]
    )

    log = SessionLog()
    log.append("user", "Run three greps", TS, 1)

    agent.turn_tool_budget = 1
    agent.turn_hard_tool_budget = 2
    agent.turn_max_iterations = 8

    await agent.run_loop(
        turn_id="t1",
        turn_dir=Path("/tmp/citrine_bug6_test1"),
        user_goal="Run three greps",
        telemetry=MagicMock(),
        session_log=log,
        system_content="system",
        active_mode="agent",
    )

    assert agent.stream_handler.stream_response.call_count == 3
    third_request = agent.stream_handler.stream_response.call_args_list[2].args[0]
    assert third_request.tools is None

    c3_events = [e for e in log.events if e.kind == "tool" and e.tool_call_id == "c3"]
    assert len(c3_events) == 1
    assert "[TOOL ERROR] Absolute tool budget exceeded" in c3_events[0].content
    assert any(
        call.kwargs.get("tool_call_id") == "c3"
        for call in agent.ui.print_tool_call.call_args_list
    )

    assert agent.ui.present_turn_response.called is True
    assert log.last_response_text() == "Final synthesized answer."


@pytest.mark.asyncio
async def test_terminal_empty_final_answer_closes_work_group_and_emits_abort_error():
    """Repeated empty final_answer terminal termination must close work group and record abort."""
    agent = _make_agent()
    agent.scribe.log_raw_response = AsyncMock()
    agent.tool_registry.drain_unlock_events.return_value = []
    agent.tool_registry.get_litellm_tools.return_value = [
        {"type": "function", "function": {"name": "final_answer"}}
    ]

    agent.stream_handler = MagicMock()
    agent.stream_handler.stream_response = AsyncMock(
        return_value=(
            "",
            {"tps": 10.0, "finish_reason": "tool_calls"},
            [
                {"id": "fa_1", "type": "function", "function": {"name": "final_answer", "arguments": "{}"}},
                {"id": "fa_2", "type": "function", "function": {"name": "final_answer", "arguments": "{}"}},
                {"id": "fa_3", "type": "function", "function": {"name": "final_answer", "arguments": "{}"}},
                {"id": "fa_4", "type": "function", "function": {"name": "final_answer", "arguments": "{}"}},
            ],
            "",
            "",
        )
    )

    agent.turn_tool_budget = 5
    agent.turn_hard_tool_budget = 10
    agent.turn_max_iterations = 8

    log = SessionLog()
    log.append("user", "Say hi", TS, 1)

    await agent.run_loop(
        turn_id="t-empty-fa",
        turn_dir=Path("/tmp/citrine_bug6_test2"),
        user_goal="Say hi",
        telemetry=MagicMock(),
        session_log=log,
        system_content="system",
        active_mode="agent",
    )

    assert agent.ui.end_work_group.called is True
    assert agent.ui.error.called is True
    assert any(
        e.kind == "system_notice" and "[TURN ABORTED]" in e.content
        for e in log.events
    )


