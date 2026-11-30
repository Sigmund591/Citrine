# Citrine
# tests/agents/test_final_answer.py
# Purpose: Regression tests for final_answer persistence. The final text must
#          enter the session log (restore/copy-last/dream chronology read it)
#          and the final_answer tool_call must get a role:tool reply so no
#          dangling tool call is replayed on subsequent requests.

import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog

TS = "2026-07-12 12:00:00"


def _make_agent() -> Any:
    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    return ReActAgent(
        llm=llm, ui=MagicMock(), scribe=MagicMock(), tool_registry=MagicMock()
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

    # 2. The final text is stored once, in the final_answer call arguments.
    #    Restore, copy-last, and turn.md read it through display_text.
    assert [e for e in log.events if e.kind == "assistant"] == [log.events[0]]
    assert log.events[0].display_text == "The answer is 42."
    assert log.last_response_text() == "The answer is 42."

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
    """The chronology reads the user-visible text of assistant events —
    a final_answer turn must produce exactly one."""
    agent = _make_agent()
    log = SessionLog()
    log.append("user", "What is the answer?", TS, 1)
    log.append("assistant", "", TS, 1, tool_calls=[{
        "id": "c1", "type": "function",
        "function": {"name": "final_answer",
                     "arguments": json.dumps({"content": "42"})},
    }])
    agent._handle_final_answer(json.dumps({"content": "42"}), log, TS, 1, "c1")

    responses = [e.display_text for e in log.events if e.kind == "assistant" and e.display_text]
    assert responses == ["42"]


def test_extract_suggested_next_steps_question():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean
    text = (
        "Yes! The most recent session we had together was a deep dive into No Man's Sky.\n\n"
        "Want to pick up any of those threads, or dive into something new?"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(text)
    assert cleaned == text
    assert steps == ["Pick up any of those threads", "Dive into something new"]


def test_extract_suggested_next_steps_bullets():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean
    text = (
        "I have finished refactoring the module.\n\n"
        "### Next Steps:\n"
        "- Run the test suite\n"
        "- Commit changes to git\n"
        "- Deploy to staging\n"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(text)
    assert cleaned == text.strip()
    assert steps == ["Run the test suite", "Commit changes to git", "Deploy to staging"]


def test_raw_text_fallback_preserves_invariants_and_calls_ui():
    """When the model produces text without calling final_answer, the loop
    synthesizes a final_answer protocol pair and presents to the UI with next_steps."""
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    agent = _make_agent()
    log = SessionLog()
    log.append("user", "Status?", TS, 1)

    raw_text = "Analysis complete. Would you like to run tests, or inspect diffs?"
    text, next_steps = extract_suggested_next_steps_and_clean(raw_text)
    assert next_steps == ["Run tests", "Inspect diffs"]

    agent._deliver_plain_text_response(
        {"content": text, "next_steps": next_steps},
        log, TS, 1, thinking="pondering", generation_telemetry={"tps": 21.46},
    )

    # 1. UI receives presentation with buttons
    agent.ui.present_turn_response.assert_called_once_with(
        text, title="test-model", next_steps=["Run tests", "Inspect diffs"],
        telemetry={"tps": 21.46},
    )

    # 2. The synthetic call carries the response once, with thinking and tps
    carrier = log.events[1]
    assert _first_call(carrier)["id"].startswith("call_synth_")
    assert json.loads(_first_call(carrier)["function"]["arguments"]) == {
        "content": text, "next_steps": ["Run tests", "Inspect diffs"],
    }
    assert (carrier.thinking, carrier.tps) == ("pondering", 21.5)
    assert [e.kind for e in log.events] == ["user", "assistant", "tool"]

    # 3. Invariant preserved: no dangling tool calls
    messages = log.to_request("sys", 100000, 1500)
    for i, msg in enumerate(messages):
        if msg.get("tool_calls"):
            following_ids = {
                m.get("tool_call_id") for m in messages[i + 1:] if m["role"] == "tool"
            }
            for tc in msg["tool_calls"]:
                assert tc["id"] in following_ids


def test_extract_and_clean_xml_tool_call_leakage():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "Here is the breakdown of the system.\n\n"
        "<tool_call>\n"
        "<function=next_steps>\n"
        '{"next_steps": ["Inspect log files", "Verify unit tests"]}\n'
        "</tool_call>"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Here is the breakdown of the system."
    assert steps == ["Inspect log files", "Verify unit tests"]


def test_extract_and_clean_unclosed_xml_tool_call():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "Analysis complete.\n\n"
        "<tool_call>\n"
        "<function=next_steps>\n"
        '{"next_steps": ["Check database", "Restart server"]}'
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Analysis complete."
    assert steps == ["Check database", "Restart server"]


def test_extract_and_clean_python_assignment():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "Refactoring complete.\n\n"
        'next_steps = ["Review diffs", "Run integration tests"]'
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Refactoring complete."
    assert steps == ["Review diffs", "Run integration tests"]


def test_extract_and_clean_empty_assignment():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "The project is up to date.\n\n"
        "next_steps = []"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "The project is up to date."
    assert steps == []


def test_handle_final_answer_fallback_text():
    """When final_answer has empty content, fallback_text from streamed clean_text is used."""
    agent = _make_agent()
    log = SessionLog()

    streamed_text = "Here is the answer that was streamed to the user."
    agent._handle_final_answer(
        json.dumps({"content": "", "next_steps": ["Follow up A"]}),
        log,
        TS,
        1,
        fallback_text=streamed_text,
    )

    agent.ui.present_turn_response.assert_called_once_with(
        streamed_text, title="test-model", next_steps=["Follow up A"]
    )


def test_extract_and_clean_fenced_final_answer():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "Friedrich Nietzsche's philosophy is characterized by a radical revaluation.\n\n"
        "### Summary\n"
        "Nietzsche's critique is a call to action.\n\n"
        "```final_answer\n"
        "{\n"
        '  "content": "Friedrich Nietzsche\'s philosophy...",\n'
        '  "next_steps": [\n'
        '    "Explore Will to Power",\n'
        '    "Analyze Amor Fati"\n'
        "  ]\n"
        "}\n"
        "```"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert "```final_answer" not in cleaned
    assert cleaned.startswith("Friedrich Nietzsche's philosophy")
    assert cleaned.endswith("Nietzsche's critique is a call to action.")
    assert steps == ["Explore Will to Power", "Analyze Amor Fati"]


def test_extract_and_clean_bare_json_final_answer():
    from src.agents.response_parser import extract_suggested_next_steps_and_clean

    raw = (
        "Overview complete.\n\n"
        "{\n"
        '  "content": "Overview complete.",\n'
        '  "next_steps": ["Step 1", "Step 2"]\n'
        "}"
    )
    cleaned, steps = extract_suggested_next_steps_and_clean(raw)
    assert cleaned == "Overview complete."
    assert steps == ["Step 1", "Step 2"]


def test_multi_tool_batch_with_final_answer_preserves_wire_invariants():
    import asyncio

    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    from unittest.mock import AsyncMock
    agent.scribe.archive_if_large = AsyncMock(side_effect=lambda name, res, folder, limit: res)
    agent.tool_registry.dispatch = MagicMock(return_value="file contents")
    agent.tool_registry.drain_unlock_events = MagicMock(return_value=[])
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = MagicMock()
    stagnation.check_iteration.return_value = None

    tool_calls = [
        {
            "id": "call_1_read",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": json.dumps({"path": "test.txt"}),
            },
        },
        {
            "id": "call_2_fa",
            "type": "function",
            "function": {
                "name": "final_answer",
                "arguments": json.dumps({"content": "Done!"}),
            },
        },
        {
            "id": "call_3_skip",
            "type": "function",
            "function": {
                "name": "list_workspaces",
                "arguments": "{}",
            },
        },
    ]

    is_final, budget_blown, any_errors = asyncio.run(
        agent._dispatch_tool_calls(
            session_log=log,
            tool_calls=tool_calls,
            clean_text="",
            budget=budget,
            stagnation=stagnation,
            iteration=1,
            timestamp=TS,
            current_turn=1,
            turn_id="turn_test_123",
            thinking="",
        )
    )

    assert is_final is True
    assert budget_blown is False
    assert any_errors is False

    # 1. Wire invariant verification: no dangling tool calls
    messages = log.to_request("sys", 100000, 1500)
    assistant_msg = next(m for m in messages if m.get("role") == "assistant" and m.get("tool_calls"))
    assert len(assistant_msg["tool_calls"]) == 3

    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    tool_ids = [m["tool_call_id"] for m in tool_msgs]
    # Exact declaration order is strictly preserved:
    # call_1, then final_answer, then trailing skipped
    assert tool_ids == ["call_1_read", "call_2_fa", "call_3_skip"]

    # 2. Skipped tool call verification
    skipped_msg = next(m for m in tool_msgs if m["tool_call_id"] == "call_3_skip")
    assert "[TOOL SKIPPED]" in skipped_msg["content"]


def test_multi_tool_batch_exception_recovery_preserves_wire_invariants(monkeypatch):
    """When a tool raises an unhandled exception mid-batch, the finally block must ensure
    all declared tool calls receive role: 'tool' events to preserve wire invariants.
    """
    import asyncio

    import pytest

    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=20, max_iterations=5)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_1_crash",
            "type": "function",
            "function": {
                "name": "crash_tool",
                "arguments": "{}",
            },
        },
        {
            "id": "call_2_unreached",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": json.dumps({"path": "foo.txt"}),
            },
        },
    ]

    async def _mock_crash(*args, **kwargs):
        raise RuntimeError("Simulated crash in single tool call execution")

    monkeypatch.setattr(agent, "_execute_single_tool_call", _mock_crash)

    with pytest.raises(RuntimeError, match="Simulated crash"):
        asyncio.run(
            agent._dispatch_tool_calls(
                session_log=log,
                tool_calls=tool_calls,
                clean_text="",
                budget=budget,
                stagnation=stagnation,
                iteration=1,
                timestamp=TS,
                current_turn=1,
                turn_id="turn_test_crash",
                thinking="",
            )
        )

    # Invariant check: despite the exception, every declared tool_call must have a matching role: tool message
    messages = log.to_request("sys", 100000, 1500)
    assistant_msg = next(m for m in messages if m.get("role") == "assistant" and m.get("tool_calls"))
    assert len(assistant_msg["tool_calls"]) == 2

    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    tool_ids = [m["tool_call_id"] for m in tool_msgs]
    assert tool_ids == ["call_1_crash", "call_2_unreached"]
    assert all("[TOOL ERROR]" in m["content"] for m in tool_msgs)


def test_multi_tool_batch_exception_recovery_with_missing_or_duplicate_ids(monkeypatch):
    """When multiple tool calls share id=None or duplicate IDs and a later call crashes,
    the finally block must emit a fallback role: 'tool' message for every unexecuted batch index."""
    import asyncio

    import pytest

    from src.agents.stagnation import StagnationDetector
    from src.agents.tool_dispatcher import ToolExecutionResult
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=20, max_iterations=5)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": None,
            "type": "function",
            "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"})},
        },
        {
            "id": None,
            "type": "function",
            "function": {"name": "crash_tool", "arguments": "{}"},
        },
    ]

    call_count = 0

    async def _mock_second_crashes(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return ToolExecutionResult(result="ok", is_error=False, elapsed_ms=1)
        raise RuntimeError("Second call with id=None crashed")

    monkeypatch.setattr(agent, "_execute_single_tool_call", _mock_second_crashes)

    with pytest.raises(RuntimeError, match="Second call with id=None crashed"):
        asyncio.run(
            agent._dispatch_tool_calls(
                session_log=log,
                tool_calls=tool_calls,
                clean_text="",
                budget=budget,
                stagnation=stagnation,
                iteration=1,
                timestamp=TS,
                current_turn=1,
                turn_id="turn_test_dup_id_crash",
                thinking="",
            )
        )

    tool_events = [e for e in log.events if e.kind == "tool"]
    assert len(tool_events) == 2
    assert tool_events[0].name == "read_file"
    assert tool_events[1].name == "crash_tool"
    assert "[TOOL ERROR]" in tool_events[1].content



def test_final_answer_with_citrine_error_does_not_terminate_on_preamble():
    """Regression: When final_answer carries a _citrine_error (e.g. backend aborted call),
    _dispatch_tool_calls must NOT treat it as a terminal response, must NOT deliver the
    preamble fallback_text, and must record the error for turn recovery."""
    import asyncio
    from unittest.mock import MagicMock

    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    agent._handle_final_answer = MagicMock()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_fa_err",
            "type": "function",
            "function": {
                "name": "final_answer",
                "arguments": "{}",
            },
            "_citrine_error": "[TOOL ERROR] LLM backend aborted tool call 'final_answer' due to invalid JSON argument syntax.",
        }
    ]

    is_final, budget_blown, any_errors = asyncio.run(
        agent._dispatch_tool_calls(
            session_log=log,
            tool_calls=tool_calls,
            clean_text="I now have complete documentation. Here is the synthesis.",
            budget=budget,
            stagnation=stagnation,
            iteration=1,
            timestamp=TS,
            current_turn=1,
            turn_id="turn_test_fa_err",
            thinking="",
        )
    )

    # Must NOT conclude turn
    assert is_final is False
    assert budget_blown is False
    assert any_errors is True
    # Must NOT have invoked _handle_final_answer with the preamble
    agent._handle_final_answer.assert_not_called()
    # Invariant: error must be recorded as role: tool
    messages = log.to_request("sys", 100000, 1500)
    tool_msg = next(m for m in messages if m.get("role") == "tool")
    assert tool_msg["tool_call_id"] == "call_fa_err"
    assert "[TOOL ERROR]" in tool_msg["content"]


def test_empty_final_answer_without_content_triggers_tool_error_and_strands():
    """Regression: Calling final_answer with empty arguments and no clean_text
    must NOT conclude the turn, must emit a tool error, and must increment stranded_count."""
    import asyncio
    from unittest.mock import MagicMock

    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    agent._handle_final_answer = MagicMock()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_empty_fa",
            "type": "function",
            "function": {
                "name": "final_answer",
                "arguments": "{}",
            },
        }
    ]

    is_final, budget_blown, any_errors = asyncio.run(
        agent._dispatch_tool_calls(
            session_log=log,
            tool_calls=tool_calls,
            clean_text="",
            budget=budget,
            stagnation=stagnation,
            iteration=1,
            timestamp=TS,
            current_turn=1,
            turn_id="turn_empty_fa",
            thinking="Planning monologue...",
        )
    )

    # 1. Must NOT conclude turn
    assert is_final is False
    assert budget_blown is False
    assert any_errors is True
    assert budget.stranded_count == 1
    agent._handle_final_answer.assert_not_called()

    # 2. Invariant: error must be recorded as role: tool with guidance
    messages = log.to_request("sys", 100000, 1500)
    tool_msg = next(m for m in messages if m.get("role") == "tool")
    assert tool_msg["tool_call_id"] == "call_empty_fa"
    assert "[TOOL ERROR] final_answer was called with empty arguments" in tool_msg["content"]
    assert "thought process was NOT seen by the user" in tool_msg["content"]

    # 3. Protocol validity: every tool_call in assistant message has matching role: tool
    asst_msg = next(m for m in messages if m.get("role") == "assistant" and m.get("tool_calls"))
    assert asst_msg["tool_calls"][0]["id"] == "call_empty_fa"


def test_empty_final_answer_with_clean_text_fallback_succeeds():
    """When final_answer has empty arguments but the model streamed clean_text,
    the fallback text must be used to conclude the turn."""
    import asyncio
    from unittest.mock import MagicMock

    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    agent._handle_final_answer = MagicMock()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    tool_calls = [
        {
            "id": "call_streamed_fa",
            "type": "function",
            "function": {
                "name": "final_answer",
                "arguments": "{}",
            },
        }
    ]

    is_final, budget_blown, any_errors = asyncio.run(
        agent._dispatch_tool_calls(
            session_log=log,
            tool_calls=tool_calls,
            clean_text="Here is the streamed rabbit hole story.",
            budget=budget,
            stagnation=stagnation,
            iteration=1,
            timestamp=TS,
            current_turn=1,
            turn_id="turn_streamed_fa",
            thinking="",
        )
    )

    assert is_final is True
    assert budget_blown is False
    assert any_errors is False
    agent._handle_final_answer.assert_called_once()
    call_kwargs = agent._handle_final_answer.call_args.kwargs
    assert call_kwargs.get("fallback_text") == "Here is the streamed rabbit hole story."


def test_empty_final_answer_repeated_aborts_on_terminal_strand():
    """Repeated empty final_answer calls must eventually blow the budget and abort the turn."""
    import asyncio
    from unittest.mock import MagicMock

    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    agent._handle_final_answer = MagicMock()
    log = SessionLog()
    budget = TurnBudget(soft_limit=10, hard_limit=15)
    stagnation = StagnationDetector()

    for i in range(4):
        tool_calls = [
            {
                "id": f"call_empty_fa_{i}",
                "type": "function",
                "function": {
                    "name": "final_answer",
                    "arguments": "{}",
                },
            }
        ]
        is_final, budget_blown, any_errors = asyncio.run(
            agent._dispatch_tool_calls(
                session_log=log,
                tool_calls=tool_calls,
                clean_text="",
                budget=budget,
                stagnation=stagnation,
                iteration=i + 1,
                timestamp=TS,
                current_turn=1,
                turn_id=f"turn_loop_{i}",
                thinking="",
            )
        )
        assert is_final is False
        assert any_errors is True
        if i < 3:
            assert budget_blown is False
        else:
            assert budget_blown is True

    assert budget.stranded_count == 4




def test_final_answer_that_cleans_to_nothing_is_rejected_not_orphaned():
    """Content that is only a next_steps payload cleans to empty text. Dispatch
    must reject it like any empty final_answer instead of ending the turn with
    an unanswered final_answer tool call and nothing shown to the user."""
    import asyncio

    from src.agents.turn_budget import TurnBudget

    agent = _make_agent()
    log = SessionLog()
    stagnation = MagicMock()
    stagnation.check_iteration.return_value = None
    only_steps = '```json\n{"next_steps": ["Run tests"]}\n```'

    is_final, _, any_errors = asyncio.run(
        agent._dispatch_tool_calls(
            session_log=log,
            tool_calls=[{
                "id": "call_fa",
                "type": "function",
                "function": {"name": "final_answer",
                             "arguments": json.dumps({"content": only_steps})},
            }],
            clean_text="",
            budget=TurnBudget(soft_limit=10, hard_limit=15),
            stagnation=stagnation,
            iteration=1,
            timestamp=TS,
            current_turn=1,
            turn_id="turn_test_empty",
            thinking="",
        )
    )

    assert not is_final
    assert any_errors
    agent.ui.present_turn_response.assert_not_called()
    answered = {e.tool_call_id for e in log.events if e.kind == "tool"}
    assert "call_fa" in answered
    errors = [e.content for e in log.events if e.kind == "tool"]
    assert errors and errors[0].startswith("[TOOL ERROR]")


def _first_call(event: Any) -> Any:
    assert event.tool_calls
    return event.tool_calls[0]


def _log_with_carrier(args: dict, content: str = "", call_id: str = "call_fa") -> SessionLog:
    log = SessionLog()
    log.append("user", "Question?", TS, 1)
    log.append(
        "assistant", content, TS, 1,
        tool_calls=[{
            "id": call_id,
            "type": "function",
            "function": {"name": "final_answer", "arguments": json.dumps(args)},
        }],
    )
    return log


def _occurrences(log: SessionLog, needle: str) -> int:
    messages = log.to_request("sys", 100000, 1500)
    return sum(
        json.dumps(m, ensure_ascii=False).count(needle) for m in messages if m["role"] != "system"
    )


def test_final_response_is_replayed_to_the_model_once():
    agent = _make_agent()
    answer = "UNIQUE-ANSWER-TEXT " * 20
    log = _log_with_carrier({"content": answer})

    agent._handle_final_answer(json.dumps({"content": answer}), log, TS, 1, "call_fa")

    assert _occurrences(log, "UNIQUE-ANSWER-TEXT") == 20  # one copy, not two
    assert [e.kind for e in log.events] == ["user", "assistant", "tool"]


def test_stored_arguments_match_the_delivered_text():
    """The stored copy must be what the user saw (cleaned, steps extracted), not the raw payload."""
    agent = _make_agent()
    raw = 'Refactoring complete.\n\nnext_steps = ["Review diffs", "Run tests"]'
    log = _log_with_carrier({"content": raw})

    agent._handle_final_answer({"content": raw}, log, TS, 1, "call_fa")

    stored = json.loads(_first_call(log.events[1])["function"]["arguments"])
    assert stored == {"content": "Refactoring complete.", "next_steps": ["Review diffs", "Run tests"]}
    assert log.last_response_text() == "Refactoring complete."


def test_streamed_prose_fallback_is_not_stored_twice():
    """Empty arguments + prose beside the call: the prose IS the answer, so it moves into the call."""
    agent = _make_agent()
    prose = "Here is the streamed answer."
    log = _log_with_carrier({"content": ""}, content=prose)

    agent._handle_final_answer(
        json.dumps({"content": ""}), log, TS, 1, "call_fa", fallback_text=prose
    )

    assert log.events[1].content == ""
    assert log.last_response_text() == prose
    assert _occurrences(log, "streamed answer") == 1


def test_distinct_commentary_beside_the_call_is_kept_but_never_the_response():
    agent = _make_agent()
    log = _log_with_carrier({"content": "The real answer."}, content="Let me wrap this up.")

    agent._handle_final_answer({"content": "The real answer."}, log, TS, 1, "call_fa")

    assert log.events[1].content == "Let me wrap this up."
    assert log.events[1].display_text == "The real answer."
    assert log.last_response_text() == "The real answer."


def test_answer_is_not_lost_when_the_call_was_never_logged():
    agent = _make_agent()
    log = SessionLog()

    agent._handle_final_answer({"content": "Orphan answer."}, log, TS, 1, "missing")

    assert log.last_response_text() == "Orphan answer."


def test_synthesized_final_answer_is_stored_once():
    """Plain-text turns get a synthetic final_answer call; the text must still appear once."""
    agent = _make_agent()
    text = "Plain text reply with no tool call."
    log = _log_with_carrier({"content": text, "next_steps": ["Go"]}, call_id="call_synth_1")

    agent._handle_final_answer(
        {"content": text, "next_steps": ["Go"]}, log, TS, 1, tool_call_id="call_synth_1"
    )

    assert _occurrences(log, "Plain text reply") == 1
    assert log.last_response_text() == text


def test_format_events_renders_the_final_response():
    from src.memory.memory_scribe import MemoryScribe

    agent = _make_agent()
    log = _log_with_carrier({"content": "Indexed answer."})
    agent._handle_final_answer({"content": "Indexed answer."}, log, TS, 1, "call_fa")

    rendered = MemoryScribe.format_events(MagicMock(), log.events)
    assert rendered.count("Indexed answer.") == 1
