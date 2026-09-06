# Citrine v0.3.0
# tests/agents/test_stuck_agent.py
# Purpose: Regression tests for stuck-agent recovery. Observed live failure
#          (2026-07-12): a model composed its entire answer inside <think>,
#          got the generic "output your final response" nudge, believed its
#          thought had already been delivered, and re-sent a previous turn's
#          reply verbatim. The recovery message must state that the thought
#          was NEVER shown to the user and anchor to the CURRENT request.

from unittest.mock import MagicMock

from src.agents.agent_loop import ReActAgent, TurnBudget


def _make_agent() -> ReActAgent:
    kernel = MagicMock()
    kernel.config = {"citrine_model": "test-model"}
    return ReActAgent(
        kernel=kernel, ui=MagicMock(), scribe=MagicMock(), tool_registry=MagicMock()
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
    assert nudge["role"] == "notice"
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
    assert user_msgs[0]["role"] == "notice"
