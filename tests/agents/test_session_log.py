# Citrine v0.3.0
# tests/agents/test_session_log.py

import json
from pathlib import Path
from src.agents.session_log import SessionLog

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
    
    # Event 2: Notice
    assert log.events[1].kind == "notice"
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
    assert v2_data["events"][1]["kind"] == "notice"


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


def test_to_request_wraps_notice_events():
    log = SessionLog()
    log.append("notice", "Budget warning", _ts(), 1)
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
    assistant_msg = [m for m in messages if m["role"] == "assistant"][0]
    assert assistant_msg["content"] == "The answer is 4."
    assert "thinking" not in assistant_msg

