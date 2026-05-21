# Citrine v0.0.5
# tests/test_agent_helpers.py
# Version: 1
# Purpose: Verifies module-level helpers and static methods in agent_loop
#          that are pure functions requiring no live kernel or UI.

import pytest
from src.agents.agent_loop import _sig
from src.agents.history import clear_old_tool_uses, trim_request_messages, append_history

# ---------------------------------------------------------------------------
# _sig — stable hash for (tool_name, args)
# ---------------------------------------------------------------------------

def test_sig_same_name_and_args_produces_same_hash():
    assert _sig("read_file", {"path": "src/main.py"}) == _sig("read_file", {"path": "src/main.py"})


def test_sig_different_names_produce_different_hashes():
    assert _sig("read_file", {"path": "a"}) != _sig("list_dir", {"path": "a"})


def test_sig_different_args_produce_different_hashes():
    assert _sig("read_file", {"path": "a.py"}) != _sig("read_file", {"path": "b.py"})


def test_sig_dict_and_json_string_args_are_equivalent():
    """A JSON string representation of args must yield the same hash as the dict."""
    import json
    args = {"path": "src/main.py", "start_line": 1}
    assert _sig("read_file", args) == _sig("read_file", json.dumps(args))


def test_sig_arg_ordering_does_not_matter():
    """sort_keys=True in _sig means argument ordering must not change the hash."""
    assert _sig("t", {"b": 2, "a": 1}) == _sig("t", {"a": 1, "b": 2})


def test_sig_non_dict_non_json_args_returns_hash():
    """Non-dict, non-JSON args should not raise; they produce some stable hash."""
    h = _sig("tool", "not-json-at-all")
    assert isinstance(h, str) and len(h) > 0


def test_sig_empty_dict_args():
    h = _sig("tool", {})
    assert isinstance(h, str) and len(h) > 0


def test_sig_none_like_empty_string_args():
    h = _sig("tool", "")
    assert isinstance(h, str) and len(h) > 0


# ---------------------------------------------------------------------------
# clear_old_tool_uses
# ---------------------------------------------------------------------------

def _make_messages(n_tool: int) -> list:
    """Build a list of tool messages for testing. Appends an assistant message so tools are eligible for clearing."""
    messages = []
    for i in range(n_tool):
        messages.append({
            "role": "tool",
            "content": f"result {i} " * 50, # large enough to trigger threshold
            "name": f"tool_{i}",
            "tool_call_id": f"id_{i}",
        })
    messages.append({"role": "assistant", "content": "thinking"})
    return messages


def test_clear_old_tool_uses_no_change_when_at_or_below_threshold():
    messages = _make_messages(4)
    original = [m.copy() for m in messages]
    clear_old_tool_uses(messages, safe_token_threshold=100000)
    assert [m["content"] for m in messages] == [m["content"] for m in original]


def test_clear_old_tool_uses_clears_oldest_when_over_threshold():
    messages = _make_messages(6)
    clear_old_tool_uses(messages, safe_token_threshold=50)
    # The oldest tools should be cleared because they precede the assistant message
    assert "cleared" in messages[0]["content"]
    assert "cleared" in messages[1]["content"]


def test_clear_old_tool_uses_preserves_non_tool_messages():
    messages = [
        {"role": "user", "content": "hello " * 50},
        {"role": "tool", "content": "r1 " * 50, "name": "t"},
        {"role": "tool", "content": "r2 " * 50, "name": "t"},
        {"role": "assistant", "content": "ok"},
    ]
    clear_old_tool_uses(messages, safe_token_threshold=50)
    # User and assistant messages must be untouched
    assert "hello" in messages[0]["content"]
    assert messages[-1]["content"] == "ok"
    # First tool message (index 1) should be cleared
    assert "cleared" in messages[1]["content"]


def test_clear_old_tool_uses_handles_tool_result_prefix_format():
    """Messages using <tool_response name="..."> format should also be counted."""
    messages = [
        {"role": "tool", "content": "<tool_response name=\"read_file\">\n" + ("r1 " * 50), "name": "read_file"},
        {"role": "tool", "content": "<tool_response name=\"grep\">\n" + ("r2 " * 50), "name": "grep"},
        {"role": "assistant", "content": "thinking"}
    ]
    clear_old_tool_uses(messages, safe_token_threshold=50)
    assert "cleared" in messages[0]["content"]


def test_clear_old_tool_uses_empty_messages_no_crash():
    messages = []
    clear_old_tool_uses(messages, safe_token_threshold=50)
    assert messages == []


# ---------------------------------------------------------------------------
# trim_request_messages
# ---------------------------------------------------------------------------

def _estimate_tokens(msg):
    content_str = str(msg.get("content", ""))
    overhead = 50 + (100 if "tool_calls" in msg else 0)
    return (len(content_str) // 3) + overhead


def test_trim_request_messages_no_change_when_under_limit():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    original_len = len(messages)
    trim_request_messages(messages, max_tokens=100_000)
    assert len(messages) == original_len


def test_trim_request_messages_removes_excess_when_over_limit():
    # Build a large history that exceeds max_tokens
    messages = [{"role": "system", "content": "sys"}]
    for i in range(20):
        messages.append({"role": "user", "content": f"long message number {i} " * 20})
        messages.append({"role": "assistant", "content": f"reply {i} " * 20})
    # Trim to a very small budget so something must be dropped
    trim_request_messages(messages, max_tokens=300)
    assert len(messages) < 41  # some messages were trimmed


def test_trim_request_messages_always_keeps_system_messages():
    sys_msg = {"role": "system", "content": "IMPORTANT SYSTEM"}
    messages = [sys_msg] + [
        {"role": "user", "content": "very long " * 50}
        for _ in range(10)
    ]
    trim_request_messages(messages, max_tokens=200)
    assert any(m.get("role") == "system" for m in messages)


def test_trim_request_messages_always_keeps_latest_user_message():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "early message " * 50},
        {"role": "assistant", "content": "early reply " * 50},
        {"role": "user", "content": "latest user message"},
    ]
    trim_request_messages(messages, max_tokens=200)
    assert any(m.get("content") == "latest user message" for m in messages)


# ---------------------------------------------------------------------------
# append_history
# ---------------------------------------------------------------------------

def test_append_history_adds_correct_keys():
    history = []
    append_history(
        history, role="user", content="hi", raw_content="hi",
        timestamp="2024-01-01T00:00:00", turn=1
    )
    assert len(history) == 1
    entry = history[0]
    assert entry["role"] == "user"
    assert entry["content"] == "hi"
    assert entry["raw_content"] == "hi"
    assert entry["timestamp"] == "2024-01-01T00:00:00"
    assert entry["turn"] == 1


def test_append_history_optional_name_field():
    history = []
    append_history(
        history, role="tool", content="result", raw_content="result",
        timestamp="t", turn=2, name="read_file"
    )
    assert history[0]["name"] == "read_file"


def test_append_history_no_name_key_when_not_provided():
    history = []
    append_history(
        history, role="assistant", content="ok", raw_content="ok",
        timestamp="t", turn=1
    )
    assert "name" not in history[0]


if __name__ == "__main__":
    pytest.main(["-v", __file__])
