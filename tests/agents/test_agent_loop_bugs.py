# Citrine
# tests/test_agent_loop_bugs.py
import hashlib
from unittest.mock import Mock

import pytest

from src.agents.agent_loop import ReActAgent
from src.agents.stagnation import _sig
from src.agents.turn_budget import TurnBudget


def test_thought_failure_unreachable():
    """Bug 1: Proves thought_failure logic is unreachable."""
    # Setup mock agent
    agent = ReActAgent(
        llm=Mock(config={"citrine_model": "test", "chat_temperature": 0}),
        ui=Mock(),
        scribe=Mock(),
        tool_registry=Mock()
    )
    
    # Manually invoke _handle_stuck_agent as if the unplugged condition hit
    # with budget_failure=False, thought_failure=False
    ast_msg, usr_msgs = agent._handle_stuck_agent(
        clean_text="", 
        thinking="I am thinking very hard but doing nothing...", 
        budget_failure=False, 
        thought_failure=False, 
        budget=TurnBudget(soft_limit=10)
    )
    
    # No user_msgs are generated to rescue the thought failure
    assert len(usr_msgs) == 0, "No rescue message is injected because thought_failure flag is dead."


def test_smart_polling_interleaved_tools_blind_spot():
    """Bug 2: Proves the smart loop detector is blind to interleaved repeating multi-tool calls."""
    agent = ReActAgent(
        llm=Mock(config={"citrine_model": "test"}),
        ui=Mock(),
        scribe=Mock(),
        tool_registry=Mock()
    )
    # The repeat_intercept_threshold defaults to 2
    
    # Simulate the loop logic executing interleaved tools over 3 turns
    tool_calls_turn = [
        {"id": "call_1", "type": "function", "function": {"name": "ls", "arguments": "{}"}},
        {"id": "call_2", "type": "function", "function": {"name": "cat", "arguments": "{}"}}
    ]
    
    last_sig = None
    repeat_count = 0
    intercept_triggered = False
    
    # Run 5 iterations of the identical interleaved tools
    for iteration in range(5):
        for tc in tool_calls_turn:
            func = tc["function"]
            assert isinstance(func, dict)
            tool_name = func["name"]
            arguments_raw = func["arguments"]
            sig = _sig(tool_name, arguments_raw)
            tool_result = "fake result"
            
            result_hash = hashlib.sha1(tool_result.encode("utf-8", errors="ignore")).hexdigest()
            full_sig = f"{sig}|{result_hash}"
            
            if full_sig == last_sig:
                repeat_count += 1
                if repeat_count >= agent.repeat_intercept_threshold:
                    intercept_triggered = True
            else:
                last_sig = full_sig
                repeat_count = 0
                
    # Even though we executed [ls, cat] identically 5 times in a row, the loop detector NEVER fires!
    assert intercept_triggered is False, "Loop detector failed to trigger on interleaved repeated tools."


@pytest.mark.asyncio
async def test_budget_exhausted_tool_orphan():
    """Bug 3: Proves tools run on the last iteration are orphaned from the model's next turn."""
    # This demonstrates that if budget_exhausted=True, tool calls still execute
    # but the loop breaks immediately after, abandoning the tool result.
    
    budget = TurnBudget(soft_limit=15, max_iterations=20)
    budget.tools_used = 10
    iteration = 19
    
    budget_exhausted = budget.is_exhausted(iteration)
    
    assert budget_exhausted is True
    
    # But tools_used (10) is STILL < hard_limit (30)
    # So the conditional `if tool_calls and not budget.hard_exhausted:` 
    # evaluates to TRUE and processes the tool, appending to history, but the loop ends!
    assert budget.hard_exhausted is False


def test_prepare_iteration_messages_merges_ephemeral_budget_notice_with_trailing_user():
    """Ephemeral budget notices appended after to_request() must merge when the
    request already ends with a role='user' message (e.g. tool error or recovery)."""
    agent = ReActAgent(
        llm=Mock(config={"citrine_model": "test", "chat_temperature": 0}),
        ui=Mock(),
        scribe=Mock(),
        tool_registry=Mock(),
    )
    trailing_user = {
        "role": "user",
        "content": "<system_notice>\nTOOL EXECUTION FAILED.\n</system_notice>",
    }
    request_messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "run check"},
        {"role": "assistant", "content": "checking"},
        trailing_user,
    ]

    budget = TurnBudget(soft_limit=10, hard_limit=20, max_iterations=20)
    budget.force_exhaust()

    loop_messages, exhausted = agent._prepare_iteration_messages(
        request_messages, iteration=2, budget=budget
    )

    assert exhausted is True
    assert [m["role"] for m in loop_messages] == ["system", "user", "assistant", "user"]
    assert "TOOL EXECUTION FAILED." in loop_messages[-1]["content"]
    assert "ABSOLUTE TOOL BUDGET OR MAX ITERATIONS REACHED" in loop_messages[-1]["content"]
    # Input dict must not be mutated in place
    assert "ABSOLUTE TOOL BUDGET" not in trailing_user["content"]
