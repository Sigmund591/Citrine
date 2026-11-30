# Citrine
# tests/agents/test_session_log.py

import json
from pathlib import Path

import pytest

from src.agents.session_log import (
    SessionLog,
    ToolResultFormatter,
    merge_consecutive_user_messages,
)


def test_v1_to_v2_migration(tmp_path: Path):
    v1_history = [
        {
            "role": "user",
            "content": "Hello",
            "raw_content": "Hello",
            "timestamp": "2026-07-12 12:00:00",
            "turn": 1
        },
        {
            "role": "user",
            "content": "<system_notice>\nBudget warning\n</system_notice>",
            "timestamp": "2026-07-12 12:00:01",
            "turn": 1
        },
        {
            "role": "assistant",
            "content": "[Metadata: Time=2026-07-12 12:00:02 | Turn=1]\nLet me run a command.",
            "tool_calls": [{"id": "call_1", "function": {"name": "run_bash_command", "arguments": "{}"}}],
            "timestamp": "2026-07-12 12:00:02",
            "turn": 1
        },
        {
            "role": "tool",
            "name": "run_bash_command",
            "content": "<tool_result>\nOutput of command\n</tool_result>",
            "tool_call_id": "call_1",
            "timestamp": "2026-07-12 12:00:03",
            "turn": 1
        }
    ]

    log_file = tmp_path / "chat_history.json"
    log_file.write_text(json.dumps(v1_history))

    log = SessionLog.from_disk(log_file)
    
    assert len(log.events) == 4
    
    # Event 1: Normal user message
    assert log.events[0].kind == "user"
    assert log.events[0].content == "Hello"
    
    # Event 2: System notice
    assert log.events[1].kind == "system_notice"
    assert log.events[1].content == "Budget warning"
    
    # Event 3: Assistant message (metadata stripped)
    assert log.events[2].kind == "assistant"
    assert log.events[2].content == "Let me run a command."
    assert log.events[2].tool_calls is not None
    assert log.events[2].tool_calls[0]["id"] == "call_1"
    
    # Event 4: Tool message (wrapper stripped)
    assert log.events[3].kind == "tool"
    assert log.events[3].content == "Output of command"
    
    # Verify to_disk output
    v2_data = log.to_disk()
    assert v2_data["schema_version"] == 2
    assert len(v2_data["events"]) == 4
    assert v2_data["events"][1]["kind"] == "system_notice"


def test_v1_migration_strips_tool_metadata_stamp(tmp_path: Path):
    """Regression: real v1 tool results carried a THREE-field stamp
    ([Metadata: Time=... | Turn=N | Tools=n/m]) which the original migration
    regex failed to match, leaving both the stamp and the <tool_result>
    wrapper in the migrated content."""
    v1_history = [
        {
            "role": "tool",
            "name": "read_file",
            "content": (
                "[Metadata: Time=2026-07-12 10:00:00 | Turn=2 | Tools=3/15]\n"
                "<tool_result>\nfile contents here\n</tool_result>"
            ),
            "tool_call_id": "call_9",
            "timestamp": "2026-07-12 10:00:00",
            "turn": 2,
        }
    ]
    log_file = tmp_path / "chat_history.json"
    log_file.write_text(json.dumps(v1_history))

    log = SessionLog.from_disk(log_file)

    assert log.events[0].content == "file contents here"


# ── to_request projection ─────────────────────────────────────────────────────

def _ts() -> str:
    return "2026-07-12 12:00:00"


def test_to_request_wraps_system_notice_events():
    log = SessionLog()
    log.append("system_notice", "Budget warning", _ts(), 1)
    messages = log.to_request("sys", 100000, 1500)

    notice_msg = messages[1]
    assert notice_msg["role"] == "user"
    assert notice_msg["content"] == "<system_notice>\nBudget warning\n</system_notice>"


def test_to_request_stamps_tool_results():
    log = SessionLog()
    log.append("tool", "raw output", _ts(), 1, name="grep", tool_call_id="c1", elapsed_ms=4500)
    messages = log.to_request("sys", 100000, 1500)

    tool_msg = messages[1]
    assert tool_msg["role"] == "tool"
    assert '<execution_metrics elapsed_ms="4500" turn="1" />' in tool_msg["content"]
    assert "<tool_result>\nraw output\n</tool_result>" in tool_msg["content"]


def test_to_request_honors_payload_token_threshold():
    log = SessionLog()
    log.append("user", "word " * 200, _ts(), 1)  # ~250 tokens
    framed = log.to_request("sys", 100000, 1500, payload_token_threshold=100)
    unframed = log.to_request("sys", 100000, 1500, payload_token_threshold=2000)

    assert "<context_document>" in framed[1]["content"]
    assert "<context_document>" not in unframed[1]["content"]


def test_to_request_counts_system_prompt_against_budget():
    """Regression: trimming must run WITH the system message included —
    otherwise a large system prompt silently overflows the context window."""
    big_system = "S" * 40_000       # ~10,050 tokens
    old_tool_result = "T" * 25_000  # ~6,300 tokens

    log = SessionLog()
    log.append("user", "small question", _ts(), 1)
    log.append("assistant", "let me check", _ts(), 1, tool_calls=[{"id": "c1"}])
    log.append("tool", old_tool_result, _ts(), 1, name="read_file", tool_call_id="c1")
    log.append("assistant", "done looking", _ts(), 1)

    # Events alone ≈ 6,600 tokens (under budget); with the system prompt they
    # exceed it, so the old tool result must be hollowed.
    messages = log.to_request(big_system, context_window=12_500, reserve_tokens=1500)

    tool_msgs = [m for m in messages if m["role"] == "tool"]
    assert tool_msgs, "tool message should be hollowed, not dropped"
    assert "[Cleared" in tool_msgs[0]["content"]
    # System message survives trimming (pinned) and stays first.
    assert messages[0]["role"] == "system"
    assert messages[0]["content"].startswith(big_system)


def test_thinking_persistence_and_clean_request_projection(tmp_path: Path):
    """Verify that thinking field is persisted to disk and cleanly excluded from LiteLLM wire format."""
    log = SessionLog()
    log.append("user", "Calculate 2+2", _ts(), 1)
    log.append(
        "assistant",
        "The answer is 4.",
        _ts(),
        1,
        thinking="The user asks for 2+2. 2 + 2 = 4.",
    )

    # 1. Verify to_disk / from_disk roundtrip preserves thinking
    log_file = tmp_path / "chat_history.json"
    log_file.write_bytes(json.dumps(log.to_disk()).encode("utf-8"))
    loaded = SessionLog.from_disk(log_file)
    assert len(loaded.events) == 2
    assert loaded.events[1].thinking == "The user asks for 2+2. 2 + 2 = 4."

    # 2. Verify to_request leaves message clean of thinking field for LiteLLM wire compatibility
    messages = loaded.to_request("sys", 100000, 1500)
    assistant_msg = next(m for m in messages if m["role"] == "assistant")
    assert assistant_msg["content"] == "The answer is 4."
    assert "thinking" not in assistant_msg


@pytest.mark.parametrize(
    "context_window, reserve_tokens, tool_chars, user_repeats, expected_budget",
    [
        pytest.param(
            5650, 1500, 8000, 400, 4150,
            id="synthetic_tight_budget",
        ),
        pytest.param(
            8192, 8192, 6000, 480, 4000,
            id="8k_fallback_floor",
        ),
    ],
)
def test_to_request_execution_order_auto_framing_budgeted(
    context_window, reserve_tokens, tool_chars, user_repeats, expected_budget,
):
    """Regression: auto-framing and stamping must run BEFORE manage_context_budget.

    If manage_context_budget ran first, a large user payload would be evaluated
    without the <context_document> / <system_notice> wrapper tokens. The budget
    pass would see total <= budget and not hollow old tool results. Then
    _auto_frame_large_payloads would inflate the payload beyond the budget ceiling.

    Parametrized over two production-relevant budget scenarios:
      - synthetic_tight_budget: a narrow synthetic window where the ~51-token
        framing overhead is the sole difference between under/over budget.
      - 8k_fallback_floor: context_window == max_output_tokens (the agent_loop
        default of 8192 for both), which collapses the budget to the 4000-token
        floor via max(4000, 8192 - 8192).
    """
    from src.agents.history import estimate_tokens

    log = SessionLog()
    ts = _ts()
    log.append("user", "initial question", ts, 1)
    log.append("assistant", "calling tool", ts, 1, tool_calls=[{"id": "c1"}])
    log.append("tool", "x" * tool_chars, ts, 1, name="read_file", tool_call_id="c1")
    log.append("assistant", "tool finished", ts, 1)
    # A large user payload that will trigger auto-framing
    log.append("user", "document content " * user_repeats, ts, 2)

    messages = log.to_request(
        "system prompt",
        context_window=context_window,
        reserve_tokens=reserve_tokens,
        payload_token_threshold=500,
    )

    tool_msg = next(m for m in messages if m["role"] == "tool")
    user_framed = [m for m in messages if m["role"] == "user"][-1]

    # Verify auto-framing was applied
    assert "<context_document>" in user_framed["content"]
    assert "<system_notice>" in user_framed["content"]

    # Verify tool was hollowed to satisfy the budget
    assert "[Cleared" in tool_msg["content"]
    assert sum(estimate_tokens(m) for m in messages) <= expected_budget


def test_to_request_does_not_mutate_event_turn_context_across_calls():
    """Regression: `_stamp_metadata` must not pop() from the live TurnEvent's
    `turn_context` dict. `to_request()` runs on every ReAct iteration within a
    turn, reusing the same underlying event; popping "scratchpad" in-place
    permanently deletes it from the event after the first call, silently
    dropping the scratchpad notes on all later iterations."""
    log = SessionLog()
    ts = _ts()
    log.append("user", "investigate the issue", ts, 1)
    log.events[0].turn_context = {"current_turn": 1, "scratchpad": "Hypothesis: index missing"}

    first = log.to_request("sys", 65535, 8192)
    first_user = next(m for m in first if m["role"] == "user")
    assert "<scratchpad>" in first_user["content"]
    assert "Hypothesis: index missing" in first_user["content"]

    # The stored event's turn_context must be untouched by the first call.
    assert log.events[0].turn_context == {
        "current_turn": 1,
        "scratchpad": "Hypothesis: index missing",
    }

    second = log.to_request("sys", 65535, 8192)
    second_user = next(m for m in second if m["role"] == "user")
    assert "<scratchpad>" in second_user["content"]
    assert "Hypothesis: index missing" in second_user["content"]


def test_to_request_strips_internal_fields_after_pipeline():
    """Verify transient pipeline fields (_tokens, _kind) are stripped before returning."""
    log = SessionLog()
    ts = _ts()
    log.append("user", "large payload " * 300, ts, 1)
    log.append("system_notice", "Nudge text", ts, 1)

    messages = log.to_request("sys", 100000, 1500, payload_token_threshold=100)
    for msg in messages:
        assert "_tokens" not in msg
        assert "_kind" not in msg
        assert "_elapsed_ms" not in msg
        assert "_turn" not in msg


def test_auto_framing_keeps_stamped_notice_outside_context_document():
    """Regression: `<system_notice>`/`<scratchpad>` stamped by `_stamp_metadata`
    must stay OUTSIDE `<context_document>` when the same user message is large
    enough to trigger `_auto_frame_large_payloads`. Previously the stamped
    prefix was already merged into `content` before framing ran, so it got
    wrapped along with the user's raw payload, burying system telemetry and
    scratchpad notes inside the user's own data block."""
    log = SessionLog()
    ts = _ts()
    log.append("user", "X" * 20000, ts, 1)
    log.events[0].turn_context = {"current_turn": 1, "scratchpad": "my critical notes"}

    messages = log.to_request("sys", 65535, 8192, payload_token_threshold=100)
    user_msg = next(m for m in messages if m["role"] == "user")
    content = user_msg["content"]

    assert "<context_document>" in content
    assert "<scratchpad>" in content
    assert "my critical notes" in content

    sp_idx = content.find("<scratchpad>")
    cd_start = content.find("<context_document>")
    cd_end = content.find("</context_document>")
    assert sp_idx < cd_start, "scratchpad must precede context_document"
    assert not (cd_start < sp_idx < cd_end), "scratchpad must not be nested inside context_document"


def test_evicted_history_ledger_prepended_to_first_user_message_not_inserted():
    """Regression: the `<evicted_history>` ledger must be prepended to the
    existing pinned first user message rather than inserted as a standalone
    message. Inserting a new message between the system message and the
    pinned first user message produced two consecutive role="user" messages,
    which strict chat-template backends (e.g. Anthropic) reject as a
    role-alternation violation."""
    log = SessionLog()
    log.append("user", "first message anchor", _ts(), 1)
    for i in range(2, 20):
        log.append("assistant", f"response {i}", _ts(), i)
        log.append("user", f"message {i} " + "Z" * 1200, _ts(), i)

    messages = log.to_request("sys", 4000, 1500, payload_token_threshold=100000)

    # No standalone system_notice-only user message should have been inserted;
    # the ledger must be folded into the first surviving user message instead.
    first_user = next(m for m in messages if m["role"] == "user")
    assert "<evicted_history>" in first_user["content"]
    assert "first message anchor" in first_user["content"]

    # The ledger-caused insertion must not itself create a duplicate leading
    # user message immediately after the system message.
    roles = [m["role"] for m in messages]
    assert not (roles[0] == "system" and roles[1] == "user" and roles[2] == "user"
                and messages[1] is not first_user), (
        "evicted_history ledger insertion must not create a standalone duplicate user message"
    )


def test_to_request_eviction_strictly_satisfies_budget_with_notice():
    """Verify that SessionLog.to_request strictly satisfies context budget even when inserting eviction notice."""
    from src.agents.history import estimate_tokens

    log = SessionLog()
    for i in range(20):
        log.append(kind="user", content=f"User message {i} " + "X" * 1200, timestamp=_ts(), turn=i)
        log.append(kind="assistant", content=f"Turn {i} " + "Y" * 1200, timestamp=_ts(), turn=i)

    cw = 8000
    reserve = 2000
    payload = log.to_request(system_content="You are Citrine.", context_window=cw, reserve_tokens=reserve)
    total_tokens = sum(estimate_tokens(m) for m in payload)
    budget = max(4000, cw - max(1500, reserve))
    assert total_tokens <= budget, f"Budget violated: {total_tokens} > {budget}"
    assert any("<evicted_history>" in m.get("content", "") for m in payload)


# ── ToolResultFormatter / SSOT for tool-result persistence ────────────────────

@pytest.mark.asyncio
async def test_append_tool_result_delegates_archival_to_formatter():
    """SessionLog.append_tool_result applies the formatter and stores the compact form."""
    archived = []

    async def fake_archiver(tool_name: str, result: str, output_folder: str, max_chars: int) -> str:
        archived.append((tool_name, result, output_folder, max_chars))
        return f"[ARCHIVED] {result[:max_chars]}"

    formatter = ToolResultFormatter(
        output_folder="/tmp/output",
        max_chars=10,
        archiver=fake_archiver,
    )

    log = SessionLog()
    await log.append_tool_result(
        tool_name="read_file",
        result="this is a very long tool result",
        timestamp=_ts(),
        turn=1,
        formatter=formatter,
        name="read_file",
        tool_call_id="call_1",
    )

    assert len(log.events) == 1
    event = log.events[0]
    assert event.kind == "tool"
    assert event.name == "read_file"
    assert event.tool_call_id == "call_1"
    assert event.content == "[ARCHIVED] this is a "
    assert archived == [("read_file", "this is a very long tool result", "/tmp/output", 10)]


@pytest.mark.asyncio
async def test_append_tool_result_skips_formatter_for_small_results():
    """Results under the formatter's max_chars threshold are stored verbatim."""
    calls = []

    async def fake_archiver(tool_name: str, result: str, output_folder: str, max_chars: int) -> str:
        calls.append((tool_name, result))
        return "should not happen"

    formatter = ToolResultFormatter(
        output_folder="/tmp/output",
        max_chars=100,
        archiver=fake_archiver,
    )

    log = SessionLog()
    await log.append_tool_result(
        tool_name="read_file",
        result="short",
        timestamp=_ts(),
        turn=1,
        formatter=formatter,
    )

    assert log.events[0].content == "short"
    assert calls == []


@pytest.mark.asyncio
async def test_append_tool_result_without_formatter_stores_raw_result():
    """When no formatter is supplied, the raw result is stored directly."""
    log = SessionLog()
    await log.append_tool_result(
        tool_name="read_file",
        result="raw output",
        timestamp=_ts(),
        turn=1,
    )
    assert log.events[0].content == "raw output"


def test_tool_execution_result_dataclass():
    """ToolExecutionResult supports attribute access."""
    from src.core.schemas import ToolExecutionResult as CoreResult
    from src.core.schemas import ToolExecutionResult

    assert ToolExecutionResult is CoreResult

    exec_res = ToolExecutionResult(
        result="output text",
        unlocked_tools=["tool_a", "tool_b"],
        is_error=False,
        target="path/to/file.py",
        elapsed_ms=42,
    )

    assert exec_res.result == "output text"
    assert exec_res.unlocked_tools == ["tool_a", "tool_b"]
    assert exec_res.is_error is False
    assert exec_res.target == "path/to/file.py"
    assert exec_res.elapsed_ms == 42


@pytest.mark.asyncio
async def test_tool_result_formatter_with_tool_execution_result():
    """ToolResultFormatter applies archival policy when passed a ToolExecutionResult."""
    from src.core.schemas import ToolExecutionResult

    archived = []

    async def fake_archiver(tool_name: str, result: str, output_folder: str, max_chars: int) -> str:
        archived.append((tool_name, result, output_folder, max_chars))
        return f"[ARCHIVED] {result[:max_chars]}"

    formatter = ToolResultFormatter(
        output_folder="/tmp/arch",
        max_chars=10,
        archiver=fake_archiver,
    )

    # Under threshold
    small_res = ToolExecutionResult(result="tiny", unlocked_tools=[], is_error=False)
    assert await formatter.format("read_file", small_res) == "tiny"
    assert archived == []

    # Over threshold
    large_res = ToolExecutionResult(result="very long tool output that exceeds limit", is_error=False)
    formatted = await formatter.format("read_file", large_res)
    assert formatted == "[ARCHIVED] very long "
    assert len(archived) == 1
    assert archived[0] == ("read_file", "very long tool output that exceeds limit", "/tmp/arch", 10)


@pytest.mark.asyncio
async def test_append_tool_result_with_tool_execution_result():
    """SessionLog.append_tool_result populates unlocked_tools and elapsed_ms from ToolExecutionResult."""
    from src.core.schemas import ToolExecutionResult

    log = SessionLog()
    exec_res = ToolExecutionResult(
        result="git status clean",
        unlocked_tools=["commit", "push"],
        is_error=False,
        target="git",
        elapsed_ms=120,
    )

    event = await log.append_tool_result(
        tool_name="git_status",
        result=exec_res,
        timestamp=_ts(),
        turn=2,
        name="git_status",
        tool_call_id="call_42",
    )

    assert event.kind == "tool"
    assert event.content == "git status clean"
    assert event.name == "git_status"
    assert event.tool_call_id == "call_42"
    assert event.unlocked_tools == ["commit", "push"]
    assert event.elapsed_ms == 120


@pytest.mark.asyncio
async def test_append_tool_result_kwargs_precedence_over_execution_result():
    """Explicit kwargs in append_tool_result override fields in ToolExecutionResult."""
    from src.core.schemas import ToolExecutionResult

    log = SessionLog()
    exec_res = ToolExecutionResult(
        result="some output",
        unlocked_tools=["from_res"],
        is_error=False,
        elapsed_ms=10,
    )

    event = await log.append_tool_result(
        tool_name="custom_tool",
        result=exec_res,
        timestamp=_ts(),
        turn=1,
        unlocked_tools=["from_kwargs"],
        elapsed_ms=99,
    )

    assert event.unlocked_tools == ["from_kwargs"]
    assert event.elapsed_ms == 99


def test_session_log_latest_turn():
    log = SessionLog()
    assert log.latest_turn == 0

    log.append("user", "first", _ts(), turn=1)
    assert log.latest_turn == 1

    log.append("assistant", "response 1", _ts(), turn=1)
    assert log.latest_turn == 1

    log.append("user", "second", _ts(), turn=2)
    assert log.latest_turn == 2

    log.append("user", "third", _ts(), turn=5)
    assert log.latest_turn == 5


def test_session_log_approx_tokens():
    """Verify approx_tokens aggregates token counts including per-message overhead."""
    log = SessionLog()
    assert log.approx_tokens == 0

    log.append("user", "hello world", _ts(), turn=1)
    # "hello world" is ~2-3 tokens + 50 overhead = ~52-53 tokens
    tokens_user = log.approx_tokens
    assert tokens_user > 50

    log.append("assistant", "response", _ts(), turn=1, tool_calls=[{"id": "call_1"}])
    # assistant message with tool_calls has 50 + 100 = 150 overhead
    tokens_both = log.approx_tokens
    assert tokens_both > tokens_user + 150


def test_to_request_merges_consecutive_system_notices():
    """Back-to-back system_notice events (e.g. stagnation + tool error) must merge
    into a single role='user' message without mutating SessionLog.events."""
    log = SessionLog()
    ts = _ts()
    log.append("user", "Fix the bug", ts, turn=1)
    log.append(
        "assistant",
        "",
        ts,
        turn=1,
        tool_calls=[{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}],
    )
    log.append("tool", "[TOOL ERROR] File not found", ts, turn=1, name="read_file", tool_call_id="c1")
    log.append("system_notice", "STAGNANT LOOP DETECTED", ts, turn=1)
    log.append("system_notice", "TOOL EXECUTION FAILED", ts, turn=1)

    messages = log.to_request("sys", 100000, 1500)

    roles = [m["role"] for m in messages]
    assert roles == ["system", "user", "assistant", "tool", "user"]
    assert "STAGNANT LOOP DETECTED" in messages[-1]["content"]
    assert "TOOL EXECUTION FAILED" in messages[-1]["content"]
    assert "\n\n" in messages[-1]["content"]
    # Underlying events remain untouched
    assert len(log.events) == 5
    assert log.events[-2].kind == "system_notice"
    assert log.events[-1].kind == "system_notice"


def test_to_request_merges_aborted_turn_notice_with_next_user_turn():
    """A [TURN ABORTED] system_notice followed by the next user turn must not emit
    two consecutive role='user' messages."""
    log = SessionLog()
    ts = _ts()
    log.append("user", "First attempt", ts, turn=1)
    log.append("assistant", "Working...", ts, turn=1)
    log.append("system_notice", "[TURN ABORTED] Context exhausted", ts, turn=1)
    log.append("user", "Try again with less context", ts, turn=2)

    messages = log.to_request("sys", 100000, 1500)

    roles = [m["role"] for m in messages]
    assert roles == ["system", "user", "assistant", "user"]
    assert "[TURN ABORTED]" in messages[-1]["content"]
    assert "Try again with less context" in messages[-1]["content"]
    for msg in messages:
        assert "_kind" not in msg
        assert "_tokens" not in msg


def test_merge_consecutive_user_messages_does_not_mutate_inputs():
    first = {"role": "user", "content": "Part A"}
    second = {"role": "user", "content": "Part B"}
    third = {"role": "user", "content": ""}

    merged = merge_consecutive_user_messages([first, second, third])

    assert len(merged) == 1
    assert merged[0]["content"] == "Part A\n\nPart B"
    assert first["content"] == "Part A"
    assert second["content"] == "Part B"






