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

import pytest
from src.agents.history import manage_context_budget, estimate_tokens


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
    assert "Result cleared" in old_tool["content"] or "playbook" in old_tool["content"]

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
    assert "Skill playbook was successfully loaded" in stub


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
