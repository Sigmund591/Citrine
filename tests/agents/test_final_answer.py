# Citrine v0.3.0
# tests/agents/test_final_answer.py
# Purpose: Regression tests for final_answer persistence. The final text must
#          enter the session log (restore/copy-last/dream chronology read it)
#          and the final_answer tool_call must get a role:tool reply so no
#          dangling tool call is replayed on subsequent requests.

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog

TS = "2026-07-12 12:00:00"


def _make_agent() -> ReActAgent:
    kernel = MagicMock()
    kernel.config = {"citrine_model": "test-model"}
    return ReActAgent(
        kernel=kernel, ui=MagicMock(), scribe=MagicMock(), tool_registry=MagicMock()
    )


def test_final_answer_persists_text_and_closes_tool_call():
    agent = _make_agent()
    log = SessionLog()
    # The dispatch path appends the assistant event carrying the tool call
    # (content is typically empty) before _handle_final_answer runs.
    log.append(
        "assistant", "", TS, 1,
        tool_calls=[{
            "id": "call_fa",
            "type": "function",
            "function": {"name": "final_answer",
                         "arguments": json.dumps({"content": "The answer is 42."})},
        }],
    )

    agent._handle_final_answer(
        json.dumps({"content": "The answer is 42.", "next_steps": ["Next?"]}),
        log, TS, 1, "call_fa",
    )

    # 1. The dangling tool call is closed with a role:tool reply.
    tool_events = [e for e in log.events if e.kind == "tool"]
    assert len(tool_events) == 1
    assert tool_events[0].tool_call_id == "call_fa"
    assert tool_events[0].name == "final_answer"

    # 2. The final text is persisted as assistant content — this is what
    #    session restore, copy-last, and the dream chronology read.
    assert log.events[-1].kind == "assistant"
    assert log.events[-1].content == "The answer is 42."

    # 3. The projected request contains no assistant tool_call without a
    #    following tool message (protocol validity).
    messages = log.to_request("sys", 100000, 1500)
    for i, msg in enumerate(messages):
        if msg.get("tool_calls"):
            following_ids = {
                m.get("tool_call_id") for m in messages[i + 1:] if m["role"] == "tool"
            }
            for tc in msg["tool_calls"]:
                assert tc["id"] in following_ids, f"dangling tool call {tc['id']}"


def test_final_answer_chronology_visibility():
    """The dream loop's chronology reads kind==assistant events with content —
    a final_answer turn must produce one."""
    agent = _make_agent()
    log = SessionLog()
    log.append("user", "What is the answer?", TS, 1)
    log.append("assistant", "", TS, 1, tool_calls=[{
        "id": "c1", "type": "function",
        "function": {"name": "final_answer",
                     "arguments": json.dumps({"content": "42"})},
    }])
    agent._handle_final_answer(json.dumps({"content": "42"}), log, TS, 1, "c1")

    responses = [e.content for e in log.events if e.kind == "assistant" and e.content]
    assert responses == ["42"]
