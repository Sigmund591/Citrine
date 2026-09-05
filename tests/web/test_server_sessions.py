# Citrine v0.2.0
# tests/web/test_server_sessions.py
# Purpose: Verify session listing, history reconstruction, deletion, and command endpoints.

import json
from datetime import datetime, timedelta
from pathlib import Path
import pytest
from starlette.testclient import TestClient

from web.server import app
from web.session import (
    _relative_time,
    reconstruct_turns_from_events,
    list_sessions,
    load_session_history,
    delete_session,
)


@pytest.fixture
def client():
    return TestClient(app)


class TestRelativeTime:
    def test_just_now(self):
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        assert _relative_time(now_str) == "just now"

    def test_minutes_ago(self):
        past = datetime.now() - timedelta(minutes=5)
        past_str = past.strftime("%Y%m%d_%H%M%S")
        assert _relative_time(past_str) == "5m ago"

    def test_hours_ago(self):
        past = datetime.now() - timedelta(hours=3)
        past_str = past.strftime("%Y%m%d_%H%M%S")
        assert _relative_time(past_str) == "3h ago"

    def test_days_ago(self):
        past = datetime.now() - timedelta(days=4)
        past_str = past.strftime("%Y%m%d_%H%M%S")
        assert _relative_time(past_str) == "4d ago"

    def test_invalid_string_fallback(self):
        assert _relative_time("invalid_format") == "invalid_format"


class TestTurnReconstruction:
    def test_reconstruct_user_and_final_answer(self):
        events = [
            {
                "kind": "user",
                "content": "Hello world",
                "timestamp": "2026-09-05 01:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "",
                "timestamp": "2026-09-05 01:00:05",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "final_answer",
                            "arguments": json.dumps({
                                "content": "I am Citrine.",
                                "next_steps": ["Step 1", "Step 2"],
                            }),
                        },
                    }
                ],
            },
            {
                "kind": "tool",
                "content": "Final answer delivered to the user.",
                "timestamp": "2026-09-05 01:00:05",
                "turn": 1,
                "name": "final_answer",
                "tool_call_id": "call_123",
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        turn = turns[0]
        assert turn["turnNumber"] == 1
        assert turn["userMessage"] == "Hello world"
        assert turn["response"] is not None
        assert turn["response"]["content"] == "I am Citrine."
        assert turn["response"]["nextSteps"] == ["Step 1", "Step 2"]
        assert turn["workGroup"]["finalized"] is True
        assert len(turn["workGroup"]["blocks"]) == 0

    def test_reconstruct_final_answer_full_lifecycle_no_duplicate_work_block(self):
        """Verify that the full final_answer protocol (assistant tool_call -> tool -> assistant final_text)
        does not duplicate the final answer inside workGroup.blocks."""
        events = [
            {
                "kind": "user",
                "content": "Hello world",
                "timestamp": "2026-09-05 01:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "",
                "timestamp": "2026-09-05 01:00:05",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "final_answer",
                            "arguments": json.dumps({
                                "content": "I am Citrine.",
                                "next_steps": ["Step 1", "Step 2"],
                            }),
                        },
                    }
                ],
            },
            {
                "kind": "tool",
                "content": "Final answer delivered to the user.",
                "timestamp": "2026-09-05 01:00:05",
                "turn": 1,
                "name": "final_answer",
                "tool_call_id": "call_123",
            },
            {
                "kind": "assistant",
                "content": "I am Citrine.",
                "timestamp": "2026-09-05 01:00:06",
                "turn": 1,
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        turn = turns[0]
        assert turn["response"] is not None
        assert turn["response"]["content"] == "I am Citrine."
        # The final answer must NOT appear inside the work group blocks
        assert len(turn["workGroup"]["blocks"]) == 0

    def test_reconstruct_tool_calls_and_stdout(self):
        events = [
            {
                "kind": "user",
                "content": "List files",
                "timestamp": "2026-09-05 01:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "Let me check the files.",
                "timestamp": "2026-09-05 01:00:02",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_bash_1",
                        "type": "function",
                        "function": {
                            "name": "run_bash_command",
                            "arguments": json.dumps({"command": "ls -la"}),
                        },
                    }
                ],
            },
            {
                "kind": "tool",
                "content": "file1.txt\nfile2.txt",
                "timestamp": "2026-09-05 01:00:03",
                "turn": 1,
                "name": "run_bash_command",
                "tool_call_id": "call_bash_1",
            },
            {
                "kind": "assistant",
                "content": "Found 2 files.",
                "timestamp": "2026-09-05 01:00:04",
                "turn": 1,
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        turn = turns[0]
        blocks = turn["workGroup"]["blocks"]
        tool_blocks = [b for b in blocks if b["kind"] == "tool"]
        assert len(tool_blocks) == 1
        assert tool_blocks[0]["name"] == "run_bash_command"
        assert tool_blocks[0]["stdout"] == "file1.txt\nfile2.txt"
        assert tool_blocks[0]["status"] == "success"

        assert turn["response"] is not None
        assert turn["response"]["content"] == "Found 2 files."


class TestSessionFilesystem:
    def test_list_and_delete_session(self, tmp_path: Path):
        citrine_dir = tmp_path / ".citrine" / "sessions"
        session_id = "20260905_120000"
        s_dir = citrine_dir / session_id
        turns_dir = s_dir / "turns" / "turn_001"
        turns_dir.mkdir(parents=True)

        (turns_dir / "turn.md").write_text("**User Goal:** Build a rocket\n", encoding="utf-8")

        sessions = list_sessions(tmp_path)
        assert len(sessions) == 1
        assert sessions[0]["id"] == session_id
        assert sessions[0]["title"] == "Build a rocket"
        assert sessions[0]["turn_count"] == 1

        # Delete session
        assert delete_session(tmp_path, session_id) is True
        assert not s_dir.exists()
        assert len(list_sessions(tmp_path)) == 0

    def test_path_traversal_protection(self, tmp_path: Path):
        with pytest.raises(ValueError):
            delete_session(tmp_path, "../../../etc/passwd")

        with pytest.raises(ValueError):
            load_session_history(tmp_path, "../hack")


class TestRestEndpoints:
    def test_get_commands(self, client: TestClient):
        response = client.get("/api/commands")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        names = [c["name"] for c in data]
        assert "help" in names
        assert "clear" in names
        assert "agent" in names

    def test_create_session(self, client: TestClient):
        response = client.post("/api/sessions")
        assert response.status_code == 200
        data = response.json()
        assert "sessionId" in data
        assert len(data["sessionId"]) > 0

    def test_list_sessions_endpoint(self, client: TestClient):
        response = client.get("/api/sessions")
        assert response.status_code == 200
        data = response.json()
        assert "sessions" in data
        assert isinstance(data["sessions"], list)

    def test_session_history_endpoint_traversal_check(self, client: TestClient):
        response = client.get("/api/sessions/..%2Fhack/history")
        assert response.status_code in (400, 404)

    def test_session_delete_endpoint_traversal_check(self, client: TestClient):
        response = client.delete("/api/sessions/..%2Fhack")
        assert response.status_code in (400, 404)

    def test_session_delete_not_found(self, client: TestClient):
        response = client.delete("/api/sessions/nonexistent_session_999")
        assert response.status_code == 404
