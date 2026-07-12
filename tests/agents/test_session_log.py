import json
import pytest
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
    assert log.events[2].tool_calls[0]["id"] == "call_1"
    
    # Event 4: Tool message (wrapper stripped)
    assert log.events[3].kind == "tool"
    assert log.events[3].content == "Output of command"
    
    # Verify to_disk output
    v2_data = log.to_disk()
    assert v2_data["schema_version"] == 2
    assert len(v2_data["events"]) == 4
    assert v2_data["events"][1]["kind"] == "notice"
