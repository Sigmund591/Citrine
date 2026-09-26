# Citrine v0.3.0
# tests/agents/test_stuck_agent.py
# Purpose: Regression tests for stuck-agent recovery. Observed live failure
#          (2026-07-12): a model composed its entire answer inside <think>,
#          got the generic "output your final response" nudge, believed its
#          thought had already been delivered, and re-sent a previous turn's
#          reply verbatim. The recovery message must state that the thought
#          was NEVER shown to the user and anchor to the CURRENT request.

from unittest.mock import MagicMock

from src.agents.agent_loop import ReActAgent
from src.agents.turn_budget import TurnBudget


def _make_agent() -> ReActAgent:
    from unittest.mock import AsyncMock
    kernel = MagicMock()
    kernel.config = {"citrine_model": "test-model"}
    scribe = MagicMock()
    scribe.log_raw_response = AsyncMock()
    return ReActAgent(
        kernel=kernel, ui=MagicMock(), scribe=scribe, tool_registry=MagicMock()
    )


def test_pure_thought_excerpt_is_labeled_undelivered():
    agent = _make_agent()
    ast_msg, _ = agent._handle_stuck_agent(
        clean_text="", thinking="The answer is 42 because...",
        budget_failure=False, thought_failure=True, budget=TurnBudget(),
    )
    assert ast_msg["role"] == "assistant"
    assert "NOT seen" in ast_msg["content"]
    assert "The answer is 42 because..." in ast_msg["content"]


def test_thought_failure_nudge_states_undelivered_and_current_request():
    agent = _make_agent()
    _, user_msgs = agent._handle_stuck_agent(
        clean_text="", thinking="composed answer here",
        budget_failure=False, thought_failure=True, budget=TurnBudget(),
    )
    assert len(user_msgs) == 1
    nudge = user_msgs[0]
    assert nudge["role"] == "system_notice"
    # The two facts that prevent the observed failure mode:
    assert "none of it" in nudge["content"]          # thought was never delivered
    assert "CURRENT request" in nudge["content"]   # do not repeat past replies
    assert "deliver that exact answer" in nudge["content"]


def test_budget_failure_forces_exhaustion():
    agent = _make_agent()
    budget = TurnBudget(soft_limit=15, hard_limit=30)
    budget.tools_used = 30
    _, user_msgs = agent._handle_stuck_agent(
        clean_text="", thinking="t",
        budget_failure=True, thought_failure=False, budget=budget,
    )
    assert budget.hard_exhausted
    assert user_msgs[0]["role"] == "system_notice"


def test_empty_output_generates_accurate_notice():
    agent = _make_agent()
    ast_msg, user_msgs = agent._handle_stuck_agent(
        clean_text="", thinking="",
        budget_failure=False, thought_failure=True, budget=TurnBudget(),
    )
    assert ast_msg["role"] == "assistant"
    assert "[No response content generated]" in ast_msg["content"]
    assert len(user_msgs) == 1
    assert "truncated" in user_msgs[0]["content"] or "NO response" in user_msgs[0]["content"]


def test_terminal_stuck_loop_aborts_cleanly(tmp_path):
    import asyncio
    from unittest.mock import AsyncMock

    from src.agents.session_log import SessionLog

    agent = _make_agent()
    mock_ui: MagicMock = MagicMock()
    agent.ui = mock_ui
    agent.stream_handler = MagicMock()
    agent.stream_handler.stream_response = AsyncMock(
        return_value=("", {"duration": 0.1, "finish_reason": "length"}, None, "", "")
    )

    telemetry = MagicMock()
    session_log = SessionLog()

    asyncio.run(
        agent.run_loop(
            turn_id="turn_test_stuck_123",
            turn_dir=tmp_path,
            user_goal="test goal",
            telemetry=telemetry,
            session_log=session_log,
            system_content="system",
        )
    )

    # 1. Telemetry must record AGENT_TERMINALLY_STUCK
    telemetry.emit.assert_any_call(
        "AGENT_TERMINALLY_STUCK",
        turn_id="turn_test_stuck_123",
        stranded_count=4,
        finish_reason="length",
    )
    # 2. UI bridge must end work group and present error
    mock_ui.end_work_group.assert_called()
    mock_ui.error.assert_called()
    assert any("Context window exhausted" in str(call) for call in mock_ui.error.call_args_list)

    # 3. Session log must contain [TURN ABORTED] system notice
    notices = [e for e in session_log.events if e.kind == "system_notice"]
    assert any("[TURN ABORTED]" in n.content for n in notices)
