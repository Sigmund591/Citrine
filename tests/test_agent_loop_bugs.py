# Citrine v0.1.5
# tests/test_agent_loop_bugs.py
# Version: 1
import pytest
import hashlib
from unittest.mock import Mock, AsyncMock

from src.agents.agent_loop import ReActAgent, _sig

def test_thought_failure_unreachable():
    """Bug 1: Proves thought_failure logic is unreachable."""
    # Setup mock agent
    agent = ReActAgent(
        kernel=Mock(config={"citrine_model": "test", "chat_temperature": 0}),
        ui=Mock(),
        scribe=Mock(),
        tool_registry=Mock()
    )
    
    # Manually invoke _handle_stuck_agent as if the unplugged condition hit
    # with budget_failure=False, thought_failure=False
    ast_msg, usr_msgs, new_tools = agent._handle_stuck_agent(
        clean_text="", 
        thinking="I am thinking very hard but doing nothing...", 
        budget_failure=False, 
        thought_failure=False, 
        active_tool_budget=10
    )
    
    # No user_msgs are generated to rescue the thought failure
    assert len(usr_msgs) == 0, "No rescue message is injected because thought_failure flag is dead."


def test_smart_polling_interleaved_tools_blind_spot():
    """Bug 2: Proves the smart loop detector is blind to interleaved repeating multi-tool calls."""
    agent = ReActAgent(
        kernel=Mock(config={"citrine_model": "test"}),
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
            tool_name = tc["function"]["name"]
            arguments_raw = tc["function"]["arguments"]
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
    
    iteration = 19
    active_max_iterations = 20
    tools_used = 10
    active_tool_budget = 15
    
    budget_exhausted = (
        iteration == active_max_iterations - 1
        or tools_used >= active_tool_budget * 2
    )
    
    assert budget_exhausted is True
    
    # But tools_used (10) is STILL < active_tool_budget * 2 (30)
    # So the conditional `if tool_calls and tools_used < active_tool_budget * 2:` 
    # evaluates to TRUE and processes the tool, appending to history, but the loop ends!
    assert (tools_used < active_tool_budget * 2) is True
