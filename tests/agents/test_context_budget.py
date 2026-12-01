# Citrine
# tests/test_context_budget.py
# Tests for the unified manage_context_budget function in history.py
#
# Covers:
#   - No-op when under budget
#   - Phase 1: hollow old tool results
#   - Phase 2: drop oldest messages when still over budget
#   - Pinned anchors (system + first user) are never dropped
#   - load_skill tool gets a different stub
#   - Token monotonicity

from typing import Any

from src.agents.history import estimate_tokens, manage_context_budget

# ── Helpers ───────────────────────────────────────────────────────────────────

def make_msg(role: str, content: str, name: str | None = None) -> dict:
    """Build a simple message dict without a cached _tokens entry."""
    m = {"role": role, "content": content}
    if name:
        m["name"] = name
    return m


def tool_msg(name: str, content: str) -> dict:
    return make_msg("tool", content, name=name)


def system_msg(content: str = "You are a helpful assistant.") -> dict:
    return make_msg("system", content)


def user_msg(content: str = "Hello!") -> dict:
    return make_msg("user", content)


def asst_msg(content: str = "Hi there!") -> dict:
    return make_msg("assistant", content)


def _trigger_budget(messages: list[dict]) -> int:
    """Return a context_window that forces manage_context_budget to act.

    budget = max(4000, context_window - 1500)
    We want budget < total, so:
      context_window - 1500 < total  =>  context_window < total + 1500
    But budget = max(4000, context_window - 1500), so if the conversation
    is large (total > 4000) we also need budget < total.
    Use context_window = total + 1000 (so budget = total - 500 < total).
    This works when total > 4000.
    """
    total = sum(estimate_tokens(m) for m in messages)
    # Make context_window such that budget = context_window - 1500 = total - 500
    # => context_window = total + 1000
    # Ensure total > 4000 so max() picks context_window - 1500
    assert total > 4000, f"Test conversation too small ({total} tokens); use larger content"
    return total + 1000  # budget will be total - 500


# ── Tests: No-op path ─────────────────────────────────────────────────────────

def test_no_op_under_budget():
    """Should not mutate messages when total is within budget."""
    messages = [system_msg(), user_msg(), asst_msg()]
    original_contents = [m["content"] for m in messages]
    manage_context_budget(messages, context_window=128_000)
    assert [m["content"] for m in messages] == original_contents


# ── Tests: Phase 1 – hollow old tool results ──────────────────────────────────

def test_phase1_hollows_old_tool_results():
    """Old tool results (before last assistant) should be stubbed out."""
    # Use large content to push well above 4000-token floor
    large_content = "x" * 25_000  # ~6250 tokens
    messages = [
        system_msg(),
        user_msg(),
        asst_msg(),
        tool_msg("read_file", large_content),   # old tool (before last asst below)
        asst_msg("Second reply."),               # most recent assistant
        tool_msg("run_command", "tiny result"),  # current tool (after last asst)
    ]
    context_window = _trigger_budget(messages)

    manage_context_budget(messages, context_window=context_window)

    # The old read_file result should have been stubbed
    old_tool = messages[3]
    assert "[Cleared" in old_tool["content"] or "Playbook" in old_tool["content"]

    # The current run_command result (after last assistant) should be untouched
    current_tool = messages[5]
    assert current_tool["content"] == "tiny result"

    # System and user messages should be untouched
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"


def test_phase1_load_skill_gets_special_stub():
    """load_skill tool results should get the skills-specific notice."""
    large_content = "y" * 25_000  # ~6250 tokens
    messages = [
        user_msg(),
        asst_msg(),
        tool_msg("load_skill", large_content),
        asst_msg("OK"),
    ]
    context_window = _trigger_budget(messages)

    manage_context_budget(messages, context_window=context_window)

    stub = messages[2]["content"]
    assert "[Playbook Cleared]" in stub


def test_phase1_tokens_cache_is_invalidated_after_hollowing():
    """After hollowing, _tokens cache should be refreshed (small stub, small count)."""
    large_content = "z" * 25_000  # ~6250 tokens
    messages = [
        user_msg(),
        asst_msg(),
        tool_msg("grep", large_content),
        asst_msg("Done."),
    ]
    context_window = _trigger_budget(messages)

    # Force the cache to be populated before the call
    for m in messages:
        estimate_tokens(m)

    manage_context_budget(messages, context_window=context_window)

    # The tool message should have been hollowed; cache re-estimated from stub
    old_tool = messages[2]
    # Recompute without cache to verify stub is small
    old_tool.pop("_tokens", None)
    assert estimate_tokens(old_tool) < 200  # stub is tiny


# ── Tests: Phase 2 – drop oldest messages ─────────────────────────────────────

def test_phase2_drops_messages_when_still_over_budget():
    """When hollowing alone is insufficient, oldest messages should be dropped."""
    # Create a large conversation with all-tiny tool results (nothing meaningful to hollow)
    messages = []
    filler = "A" * 500  # ~125 tokens each
    for i in range(40):
        messages.append(user_msg(f"User message {i}: " + filler))
        messages.append(asst_msg(f"Assistant response {i}: " + filler))

    total = sum(estimate_tokens(m) for m in messages)
    assert total > 4000
    # Budget = total // 3 (less than total, forces Phase 2)
    # context_window = budget + 1500 to make budget = total // 3
    budget = total // 3
    context_window = budget + 1500

    before_count = len(messages)
    manage_context_budget(messages, context_window=context_window)

    # Should have fewer messages now
    assert len(messages) < before_count


def test_phase2_always_keeps_system_message():
    """System message (index 0) must never be dropped."""
    sys = system_msg("Important system instructions.")
    messages = [sys]
    filler = "B" * 500
    for i in range(30):
        messages.append(user_msg(f"User turn {i}: " + filler))
        messages.append(asst_msg(f"Agent turn {i}: " + filler))

    total = sum(estimate_tokens(m) for m in messages)
    budget = total // 3
    context_window = budget + 1500

    manage_context_budget(messages, context_window=context_window)

    # System message must still be present
    assert any(m["content"] == sys["content"] for m in messages)


def test_phase2_always_keeps_first_user_message():
    """The first user message (original task anchor) must never be dropped."""
    first_user = user_msg("My original question is very important.")
    messages = [system_msg(), first_user]
    filler = "C" * 500
    for i in range(25):
        messages.append(asst_msg(f"Response {i}: " + filler))
        messages.append(user_msg(f"Follow-up {i}: " + filler))

    total = sum(estimate_tokens(m) for m in messages)
    budget = total // 3
    context_window = budget + 1500

    manage_context_budget(messages, context_window=context_window)

    # First user message must still be in the list
    user_contents = [m["content"] for m in messages if m["role"] == "user"]
    assert first_user["content"] in user_contents


# ── Tests: No tool messages path ──────────────────────────────────────────────

def test_no_tool_messages_goes_straight_to_phase2():
    """Conversations with no tool results should still be trimmed via phase 2."""
    messages = []
    filler = "D" * 500
    for i in range(40):
        messages.append(user_msg(f"question {i}: " + filler))
        messages.append(asst_msg(f"answer {i}: " + filler))

    total = sum(estimate_tokens(m) for m in messages)
    budget = total // 4
    context_window = budget + 1500

    before_count = len(messages)
    manage_context_budget(messages, context_window=context_window)

    # Must have been trimmed
    assert len(messages) < before_count


# ── Tests: Edge cases ─────────────────────────────────────────────────────────

def test_empty_messages():
    """Should not crash on empty message list."""
    messages = []
    manage_context_budget(messages, context_window=8192)
    assert messages == []


def test_single_system_message():
    """Should not crash or drop a single small system message under budget."""
    messages = [system_msg("Only message.")]
    # Small context window — but budget = max(4000, cw-1500) = 4000
    # A single tiny system message is << 4000 tokens, so no-op
    manage_context_budget(messages, context_window=100)
    assert len(messages) == 1


def test_tokens_always_decrease_or_stay_same():
    """Total tokens after management should never increase."""
    large_content = "E" * 25_000  # ~6250 tokens
    messages = [
        system_msg(),
        user_msg("Tell me something."),
        asst_msg(),
        tool_msg("read_file", large_content),
        asst_msg("Here is what I found."),
        tool_msg("write_file", large_content),
        asst_msg("Done."),
    ]
    total_before = sum(estimate_tokens(m) for m in messages)
    context_window = _trigger_budget(messages)
    manage_context_budget(messages, context_window=context_window)
    total_after = sum(estimate_tokens(m) for m in messages)
    assert total_after <= total_before


# ── Tests: Smart stubs & Eviction summaries & Density estimation ────────────

def test_smart_stub_contains_tool_name():
    """Smart stub should contain the name of the tool cleared."""
    large_content = "def foo():\n    pass\n" * 800
    messages = [
        user_msg("Test"),
        asst_msg("Running tool"),
        tool_msg("read_file", large_content),
        asst_msg("Finished tool"),
    ]
    context_window = _trigger_budget(messages)
    manage_context_budget(messages, context_window=context_window)
    assert "[Cleared | read_file |" in messages[2]["content"]


def test_smart_stub_detects_error():
    """Smart stub should report Error when tool output contains failure signals."""
    large_content = "Traceback (most recent call last):\n  File 'main.py', line 10\nSyntaxError: invalid syntax\n" * 200
    messages = [
        user_msg("Run code"),
        asst_msg("Executing"),
        tool_msg("python_runner", large_content),
        asst_msg("Done"),
    ]
    context_window = _trigger_budget(messages)
    manage_context_budget(messages, context_window=context_window)
    assert "| Error |" in messages[2]["content"]


def test_smart_stub_includes_preview():
    """Smart stub should include the first non-XML preview line."""
    large_content = "Line 1: Important findings here.\nLine 2: More info.\n" * 300
    messages = [
        user_msg("Find info"),
        asst_msg("Searching"),
        tool_msg("grep_search", large_content),
        asst_msg("Results collected"),
    ]
    context_window = _trigger_budget(messages)
    manage_context_budget(messages, context_window=context_window)
    assert "Line 1: Important findings here." in messages[2]["content"]


def test_eviction_returns_summaries():
    """Phase 2 should return a non-empty list of eviction summaries."""
    messages = []
    filler = "x = 1;\n" * 100
    for i in range(10):
        messages.append(user_msg(f"User turn {i} " + filler))
        messages.append(asst_msg(f"Agent turn {i} " + filler))

    total = sum(estimate_tokens(m) for m in messages)
    budget = total // 3
    context_window = budget + 1500
    evicted = manage_context_budget(messages, context_window=context_window)
    assert len(evicted) > 0
    assert any("[User:" in s or "[Assistant:" in s for s in evicted)


def test_eviction_skips_tool_messages():
    """Tool messages should not produce standalone eviction summary lines."""
    from src.agents.history import _eviction_summary
    assert _eviction_summary(tool_msg("grep", "results")) is None


def test_eviction_captures_tool_call_names():
    """Assistant messages with tool_calls should format tool names in eviction summary."""
    from src.agents.history import _eviction_summary
    msg = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "read_file"}}, {"function": {"name": "run_command"}}],
    }
    summary = _eviction_summary(msg)
    assert summary == "[Assistant called: read_file, run_command]"


def test_density_estimator_prose_vs_code():
    """Code/JSON should estimate higher token count than prose of same length."""
    from src.utils.llm_utils import estimate_tokens as est
    prose = "The quick brown fox jumps over the lazy dog. " * 10
    code = "if (x == 1) { obj['key'] = (a + b) / c; return true; }\n" * 10
    min_len = min(len(prose), len(code))
    prose_sample = prose[:min_len]
    code_sample = code[:min_len]

    assert est(code_sample) > est(prose_sample)


def test_no_eviction_when_under_budget():
    """No eviction summaries returned when under budget."""
    messages = [system_msg(), user_msg(), asst_msg()]
    evicted = manage_context_budget(messages, context_window=128_000)
    assert evicted == []


def test_phase2_drops_assistant_and_tools_atomically():
    """Phase 2 must drop assistant messages with tool calls together with their child tool responses."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "Hello"},
        {
            "role": "assistant",
            "content": "Large assistant thought " + "Z" * 8000,
            "tool_calls": [
                {"id": "call_1", "function": {"name": "read_file"}},
                {"id": "call_2", "function": {"name": "read_file"}},
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "name": "read_file", "content": "result 1"},
        {"role": "tool", "tool_call_id": "call_2", "name": "read_file", "content": "result 2"},
        {"role": "assistant", "content": "I finished the task."},
        {"role": "user", "content": "Next question: " + "X" * 16000},
        {"role": "assistant", "content": "Answer: " + "Y" * 16000},
    ]

    total = sum(estimate_tokens(m) for m in messages)
    budget = total - 500
    context_window = budget + 1500

    manage_context_budget(messages, context_window=context_window)

    # Invariant: No orphaned tool messages without their parent assistant message
    remaining_tool_ids = {
        str(m.get("tool_call_id"))
        for m in messages
        if isinstance(m, dict) and m.get("role") == "tool" and m.get("tool_call_id")
    }
    remaining_assistant_calls = set()
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "assistant":
            tool_calls = m.get("tool_calls")
            if isinstance(tool_calls, list):
                for tc in tool_calls:
                    if isinstance(tc, dict):
                        call_id = tc.get("id")
                        if isinstance(call_id, str):
                            remaining_assistant_calls.add(call_id)

    # Every remaining tool message must have a corresponding assistant tool_call
    assert remaining_tool_ids.issubset(remaining_assistant_calls)
    # The evicted assistant and its tools should not be present
    assert "call_1" not in remaining_tool_ids
    assert "call_2" not in remaining_tool_ids
    assert [m.get("role") for m in messages if isinstance(m, dict)] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_phase2_drops_assistant_and_non_contiguous_tools_atomically():
    """Phase 2 must atomically drop all tool responses belonging to an assistant even if
    separated by an interleaved system notice or middleware message."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "Hello"},
        {
            "role": "assistant",
            "content": "Thought " + "Z" * 8000,
            "tool_calls": [
                {"id": "call_1", "function": {"name": "read_file"}},
                {"id": "call_2", "function": {"name": "read_file"}},
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "name": "read_file", "content": "result 1"},
        {"role": "system", "content": "<system_notice>Memory update</system_notice>"},
        {"role": "tool", "tool_call_id": "call_2", "name": "read_file", "content": "result 2"},
        {"role": "assistant", "content": "Finished."},
        {"role": "user", "content": "Next: " + "X" * 16000},
    ]

    total = sum(estimate_tokens(m) for m in messages)
    budget = total - estimate_tokens(messages[2]) - estimate_tokens(messages[3]) + 10
    context_window = budget + 1500

    manage_context_budget(messages, context_window=context_window)

    remaining_tool_ids = {
        m.get("tool_call_id")
        for m in messages
        if isinstance(m, dict) and m.get("role") == "tool"
    }
    # Neither tool 1 nor tool 2 should remain orphaned
    assert "call_1" not in remaining_tool_ids
    assert "call_2" not in remaining_tool_ids


def test_phase2_drops_tool_message_evicts_parent_assistant_atomically():
    """Phase 2 encountering a tool message must evict its parent assistant and all sibling tool responses."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "tool", "tool_call_id": "call_1", "name": "read_file", "content": "result 1"},
        {"role": "user", "content": "Hello"},
        {
            "role": "assistant",
            "content": "Thought " + "Z" * 8000,
            "tool_calls": [
                {"id": "call_1", "function": {"name": "read_file"}},
                {"id": "call_2", "function": {"name": "read_file"}},
            ],
        },
        {"role": "tool", "tool_call_id": "call_2", "name": "read_file", "content": "result 2"},
        {"role": "assistant", "content": "Done."},
        {"role": "user", "content": "Final: " + "X" * 16000},
    ]

    total = sum(estimate_tokens(m) for m in messages)
    budget = total - 100
    context_window = budget + 1500

    manage_context_budget(messages, context_window=context_window)

    roles = [m.get("role") for m in messages if isinstance(m, dict)]
    assert "tool" not in roles
    # The parent assistant with tool_calls should also be evicted
    assert not any(m.get("tool_calls") for m in messages if isinstance(m, dict))


def test_context_budget_strictly_monotone_including_eviction_notice():
    """Phase 2 eviction must reserve headroom so that injecting the resulting eviction ledger never breaches budget."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "Initial user prompt"},
    ]

    for i in range(15):
        messages.append({"role": "assistant", "content": f"Turn {i} " + "X" * 1200})
        messages.append({"role": "user", "content": f"User follow-up {i} " + "Y" * 1200})

    # Context window set so budget = 6000 tokens
    context_window = 7500
    reserve_tokens = 1500
    budget = max(4000, context_window - max(1500, reserve_tokens))

    evicted = manage_context_budget(messages, context_window=context_window, reserve_tokens=reserve_tokens)
    assert evicted, "Expected Phase 2 to evict messages"

    ledger = "<evicted_history>\n" + "\n".join(evicted[-15:]) + "\n</evicted_history>"
    notice_msg = {"role": "user", "content": f"<system_notice>\n{ledger}\n</system_notice>"}
    messages.insert(1, notice_msg)

    final_tokens = sum(estimate_tokens(m) for m in messages)
    assert final_tokens <= budget, f"Budget violated: {final_tokens} > {budget}"


def test_manage_context_budget_safety_margin_on_large_reserve():
    """Verify that when reserve_tokens > 1500, a safety margin is subtracted to leave headroom."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "Initial user prompt"},
        {"role": "assistant", "content": "Assistant response " + "A" * 16000},
        {"role": "tool", "content": "Tool result " + "B" * 16000, "name": "read_file", "tool_call_id": "call_1"},
        {"role": "assistant", "content": "Assistant follow up"},
        {"role": "user", "content": "Next request"},
    ]
    # Context window: 30000, reserve_tokens: 8000
    # Expected budget = 30000 - 8000 - (8000 * 0.5) = 18000 tokens
    context_window = 30000
    reserve_tokens = 8000
    expected_budget = 30000 - 8000 - 4000  # 18000

    manage_context_budget(messages, context_window=context_window, reserve_tokens=reserve_tokens)

    final_tokens = sum(estimate_tokens(m) for m in messages)
    assert final_tokens <= expected_budget


# ── Phase 2 role-alternation safety ────────────────────────────────────────────

def test_phase2_eviction_never_leaves_adjacent_same_role_messages():
    """Regression: Phase 2 previously evicted plain user/assistant messages one
    at a time. If the budget check stopped the loop right after removing a lone
    message (e.g. an assistant reply), its role-partner survived orphaned next
    to the pinned first-user anchor, producing two adjacent messages of the same
    role. Strict chat-template backends (e.g. Anthropic) reject payloads that
    don't strictly alternate user/assistant. Plain messages must now be evicted
    in pairs with their immediate successor so no eviction batch can strand an
    orphan."""
    messages = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "first message anchor"},
    ]
    for i in range(2, 40):
        messages.append({"role": "assistant", "content": f"response {i}"})
        messages.append({"role": "user", "content": f"message {i} " + "Z" * 1200})

    manage_context_budget(messages, context_window=4000, reserve_tokens=1500)

    roles = [m.get("role") for m in messages]
    for i in range(len(roles) - 1):
        assert not (
            roles[i] == roles[i + 1] and roles[i] in ("user", "assistant")
        ), f"Adjacent same-role messages at indices {i}, {i + 1}: {roles[i]!r}"


def test_phase2_pairs_plain_messages_but_leaves_tool_call_pairing_intact():
    """Verify the plain-message pairing added for role-alternation safety does
    not interfere with the existing atomic tool_calls/tool eviction pairing."""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "You are Citrine."},
        {"role": "user", "content": "first message anchor"},
        {"role": "assistant", "content": "plain reply, no tool_calls"},
        {"role": "user", "content": "follow-up " + "X" * 1500},
    ]
    for i in range(10):
        messages.append({"role": "assistant", "content": f"plain reply {i} " + "P" * 1500})
        messages.append({"role": "user", "content": f"plain follow-up {i} " + "Q" * 1500})
    messages.append(
        {
            "role": "assistant",
            "content": "calling a tool",
            "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}],
        }
    )
    messages.append({"role": "tool", "content": "tool output " + "Y" * 1500, "name": "read_file", "tool_call_id": "call_1"})
    messages.append({"role": "assistant", "content": "final reply " + "Z" * 1500})

    evicted = manage_context_budget(messages, context_window=4000, reserve_tokens=1500)
    assert evicted

    # No orphaned tool message (its parent assistant must go with it, or neither).
    for m in messages:
        if m.get("role") == "tool":
            tc_id = m.get("tool_call_id")
            assert any(
                mm.get("role") == "assistant"
                and any(tc.get("id") == tc_id for tc in mm.get("tool_calls", []) if isinstance(tc, dict))
                for mm in messages
            ), "tool message survived without its parent assistant tool_calls message"

    roles = [m.get("role") for m in messages]
    for i in range(len(roles) - 1):
        assert not (
            roles[i] == roles[i + 1] and roles[i] in ("user", "assistant")
        ), f"Adjacent same-role messages at indices {i}, {i + 1}: {roles[i]!r}"


def test_phase2_preserves_current_user_prompt_and_chronological_eviction_order():
    """Regression: Phase 2 must never evict the active turn's user prompt in favor
    of an oversized Turn 1 prompt, and eviction summaries must be in chronological order."""
    messages = [
        {"role": "system", "content": "S" * 4000},
        {"role": "user", "content": "U1 " * 3000},
        {"role": "assistant", "content": "A1 " * 2000},
        {"role": "user", "content": "CURRENT TURN 2 QUESTION: What is 2+2?"},
    ]
    evicted = manage_context_budget(messages, context_window=5500, reserve_tokens=1500)

    remaining_contents = [m["content"] for m in messages]
    assert any("CURRENT TURN 2 QUESTION" in c for c in remaining_contents)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert len(evicted) == 2
    assert evicted[0].startswith('[User: "U1')
    assert evicted[1].startswith('[Assistant: "A1')


def test_phase2_preserves_active_iteration_tool_call_and_result():
    """Active iteration assistant tool_calls and trailing tool results must survive Phase 2."""
    from src.agents.session_log import SessionLog

    # 1. Single-turn in-flight tool iteration exceeding budget
    log = SessionLog()
    log.append("user", "Read the large config file", "2026-01-01 00:00:00", 1)
    log.append(
        "assistant",
        "",
        "2026-01-01 00:00:01",
        1,
        tool_calls=[
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"cfg.txt"}'},
            }
        ],
    )
    log.append(
        "tool",
        "line=value\n" * 1000,
        "2026-01-01 00:00:02",
        1,
        name="read_file",
        tool_call_id="call_1",
    )

    req_msgs = log.to_request(
        system_content="S" * 6000,
        context_window=6000,
        reserve_tokens=1500,
    )

    tool_msgs = [m for m in req_msgs if m.get("role") == "tool" and m.get("tool_call_id") == "call_1"]
    assert len(tool_msgs) == 1
    assert any(m.get("role") == "assistant" and m.get("tool_calls") for m in req_msgs)
    assert "line=value" in tool_msgs[0]["content"]
    assert "[TRUNCATED" in tool_msgs[0]["content"]
    assert sum(estimate_tokens(m) for m in req_msgs) <= 4500

    # 2. Multi-turn history with active tool iteration: Turn 1 evicts before Turn 2
    multi_log = SessionLog()
    multi_log.append("user", "Turn 1 task " + "A" * 2000, "2026-01-01 00:00:00", 1)
    multi_log.append("assistant", "Turn 1 done " + "B" * 2000, "2026-01-01 00:00:01", 1)
    multi_log.append("user", "CURRENT TURN 2 TASK", "2026-01-01 00:01:00", 2)
    multi_log.append(
        "assistant",
        "",
        "2026-01-01 00:01:01",
        2,
        tool_calls=[
            {
                "id": "call_2",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"big.txt"}'},
            }
        ],
    )
    multi_log.append(
        "tool",
        "important_key=123\n" * 800,
        "2026-01-01 00:01:02",
        2,
        name="read_file",
        tool_call_id="call_2",
    )

    multi_msgs = multi_log.to_request(
        system_content="S" * 5000,
        context_window=6000,
        reserve_tokens=1500,
    )
    assert [m["role"] for m in multi_msgs] == ["system", "user", "assistant", "tool"]
    assert any("CURRENT TURN 2 TASK" in str(m.get("content", "")) for m in multi_msgs)
    assert not any("B" * 200 in str(m.get("content", "")) for m in multi_msgs)
    multi_tools = [m for m in multi_msgs if m.get("role") == "tool" and m.get("tool_call_id") == "call_2"]
    assert len(multi_tools) == 1
    assert any(m.get("role") == "assistant" and m.get("tool_calls") for m in multi_msgs)
    assert sum(estimate_tokens(m) for m in multi_msgs) <= 4500






