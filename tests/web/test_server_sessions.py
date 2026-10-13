# Citrine
# tests/web/test_server_sessions.py
# Purpose: Verify session listing, history reconstruction, deletion, and command endpoints.

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from src.core.probes import (
    get_memory_metrics,
    get_system_info,
)
from src.web.reconstruction import reconstruct_turns_from_events
from src.web.server import app
from src.web.session_store import (
    _relative_time,
    delete_session,
    generate_session_id,
    list_sessions,
    load_session_history,
)


@pytest.fixture
def client():
    return TestClient(app)


class TestRelativeTime:
    def test_just_now(self):
        now_str = generate_session_id()
        assert _relative_time(now_str) == "just now"

    def test_minutes_ago(self):
        past = datetime.now() - timedelta(minutes=5)
        past_str = generate_session_id(now=past)
        assert _relative_time(past_str) == "5m ago"

    def test_hours_ago(self):
        past = datetime.now() - timedelta(hours=3)
        past_str = generate_session_id(now=past)
        assert _relative_time(past_str) == "3h ago"

    def test_days_ago(self):
        past = datetime.now() - timedelta(days=4)
        past_str = generate_session_id(now=past)
        assert _relative_time(past_str) == "4d ago"

    def test_suffixed_session_relative_time(self):
        past = datetime.now() - timedelta(minutes=10)
        past_str = generate_session_id(now=past, suffix="preview123")
        assert _relative_time(past_str) == "10m ago"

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

    def test_reconstruct_gated_tool_approval_metadata(self):
        """Verify that historical session reconstruction restores approval metadata and diffs."""
        events = [
            {
                "kind": "user",
                "content": "Create test.py and edit it",
                "timestamp": "2026-09-05 01:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "",
                "timestamp": "2026-09-05 01:00:01",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_wf_1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps({"path": "test.py", "content": "print('hi')\n"}),
                        },
                    },
                    {
                        "id": "call_wf_edit_1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps({"path": "test.py", "target": "print('hi')", "content": "print('hello')"}),
                        },
                    },
                    {
                        "id": "call_rej_1",
                        "type": "function",
                        "function": {
                            "name": "run_bash_command",
                            "arguments": json.dumps({"command": "rm -rf /"}),
                        },
                    },
                ],
            },
            {
                "kind": "tool",
                "content": "[SYSTEM SUCCESS: NEW FILE: test.py (1 lines)]\n\nprint('hi')\n",
                "timestamp": "2026-09-05 01:00:02",
                "turn": 1,
                "name": "write_file",
                "tool_call_id": "call_wf_1",
            },
            {
                "kind": "tool",
                "content": "[SYSTEM SUCCESS] Applied 1 edit(s) to test.py\n\n```diff\n--- test.py\n+++ test.py\n@@ -1 +1 @@\n-print('hi')\n+print('hello')\n```",
                "timestamp": "2026-09-05 01:00:03",
                "turn": 1,
                "name": "write_file",
                "tool_call_id": "call_wf_edit_1",
            },
            {
                "kind": "tool",
                "content": "[TOOL SKIPPED] User rejected execution.",
                "timestamp": "2026-09-05 01:00:04",
                "turn": 1,
                "name": "run_bash_command",
                "tool_call_id": "call_rej_1",
            },
            {
                "kind": "assistant",
                "content": "Done.",
                "timestamp": "2026-09-05 01:00:05",
                "turn": 1,
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        blocks = turns[0]["workGroup"]["blocks"]
        assert len(blocks) == 3

        # 1. New file write
        assert blocks[0]["name"] == "write_file"
        assert blocks[0]["target"] == "test.py new !"
        assert blocks[0]["status"] == "success"
        assert blocks[0]["approval"]["decision"] == "unknown"
        assert "+print('hi')" in blocks[0]["approval"]["diff"]

        # 2. File edit with diff
        assert blocks[1]["name"] == "write_file"
        assert blocks[1]["status"] == "success"
        assert blocks[1]["approval"]["decision"] == "unknown"
        assert "-print('hi')" in blocks[1]["approval"]["diff"]
        assert "+print('hello')" in blocks[1]["approval"]["diff"]

        # 3. Rejected command
        assert blocks[2]["name"] == "run_bash_command"
        assert blocks[2]["status"] == "error"
        assert blocks[2]["approval"]["decision"] == "rejected"

    def test_reconstruct_thinking_blocks(self):
        """Verify that thinking blocks are restored on reload from event.thinking or <think> tags."""
        events = [
            {
                "kind": "user",
                "content": "Why is the sky blue?",
                "timestamp": "2026-09-05 02:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "Let me search Rayleigh scattering.",
                "thinking": "The user is asking about atmospheric optics. Rayleigh scattering explains the blue color.",
                "timestamp": "2026-09-05 02:00:01",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_search_1",
                        "type": "function",
                        "function": {
                            "name": "web_search",
                            "arguments": json.dumps({"query": "Rayleigh scattering"}),
                        },
                    }
                ],
            },
            {
                "kind": "tool",
                "content": "Rayleigh scattering is the scattering of light by particles.",
                "timestamp": "2026-09-05 02:00:02",
                "turn": 1,
                "name": "web_search",
                "tool_call_id": "call_search_1",
            },
            {
                "kind": "assistant",
                "content": "<think>Now synthesize the final explanation for the user.</think>The sky appears blue due to Rayleigh scattering.",
                "timestamp": "2026-09-05 02:00:03",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_fa_1",
                        "type": "function",
                        "function": {
                            "name": "final_answer",
                            "arguments": json.dumps({"content": "The sky appears blue due to Rayleigh scattering."}),
                        },
                    }
                ],
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        blocks = turns[0]["workGroup"]["blocks"]

        # Block 0: Thinking block from event["thinking"]
        assert blocks[0]["kind"] == "thinking"
        assert blocks[0]["title"] == "Thinking"
        assert "Rayleigh scattering explains" in blocks[0]["content"]
        assert blocks[0]["finalized"] is True

        # Block 1: Tool call
        assert blocks[1]["kind"] == "tool"
        assert blocks[1]["name"] == "web_search"

        # Block 2: Intermediate commentary
        assert blocks[2]["kind"] == "agent"
        assert blocks[2]["content"] == "Let me search Rayleigh scattering."

        # Block 3: Thinking block extracted from <think> tag
        assert blocks[3]["kind"] == "thinking"
        assert blocks[3]["title"] == "Thinking"
        assert blocks[3]["content"] == "Now synthesize the final explanation for the user."

        # Final response
        assert turns[0]["response"]["content"] == "The sky appears blue due to Rayleigh scattering."

    def test_reconstruct_thinking_blocks_deduplication(self):
        """Verify that identical thinking blocks preceding final_answer are not duplicated on reload."""
        events = [
            {
                "kind": "user",
                "content": "Tell me a joke",
                "timestamp": "2026-09-05 03:00:00",
                "turn": 1,
            },
            {
                "kind": "assistant",
                "content": "Thinking about a programming joke.",
                "thinking": "I should tell a joke about recursion or off-by-one errors.",
                "timestamp": "2026-09-05 03:00:01",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_fa_joke",
                        "type": "function",
                        "function": {
                            "name": "final_answer",
                            "arguments": json.dumps({"content": "Why do programmers prefer dark mode? Because light attracts bugs."}),
                        },
                    }
                ],
            },
            {
                "kind": "tool",
                "content": "Final answer delivered to the user.",
                "timestamp": "2026-09-05 03:00:02",
                "turn": 1,
                "name": "final_answer",
                "tool_call_id": "call_fa_joke",
            },
            {
                "kind": "assistant",
                "content": "Why do programmers prefer dark mode? Because light attracts bugs.",
                "thinking": "I should tell a joke about recursion or off-by-one errors.",
                "timestamp": "2026-09-05 03:00:03",
                "turn": 1,
            },
        ]

        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        blocks = turns[0]["workGroup"]["blocks"]

        thinking_blocks = [b for b in blocks if b["kind"] == "thinking"]
        assert len(thinking_blocks) == 1
        assert thinking_blocks[0]["content"] == "I should tell a joke about recursion or off-by-one errors."
        assert turns[0]["response"]["content"] == "Why do programmers prefer dark mode? Because light attracts bugs."

    def test_reconstruct_system_notice_blocks(self):
        """Verify that system_notice events are reconstructed into workGroup notice blocks."""
        events = [
            {"kind": "user", "content": "Run task", "timestamp": "2026-09-05 01:00:00", "turn": 1},
            {"kind": "system_notice", "content": "Stagnation warning", "timestamp": "2026-09-05 01:00:01", "turn": 1},
            {"kind": "assistant", "content": "Done", "timestamp": "2026-09-05 01:00:04", "turn": 1},
        ]
        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        blocks = turns[0]["workGroup"]["blocks"]
        notice_blocks = [b for b in blocks if b["kind"] == "notice"]
        assert len(notice_blocks) == 1
        assert notice_blocks[0]["text"] == "Stagnation warning"

    def test_direct_import_from_web_reconstruction(self):
        """Verify that reconstruct_turns_from_events is directly importable from web.reconstruction."""
        from src.web.reconstruction import reconstruct_turns_from_events as direct_fn

        events = [{"kind": "user", "content": "Hello", "turn": 1}]
        turns = direct_fn(events)
        assert len(turns) == 1
        assert turns[0]["userMessage"] == "Hello"

    def test_reconstruct_tool_error_detection_preserves_non_error_content(self):
        """Verify that tool outputs containing '<error>' inside code are not false-flagged as errors,
        while actual tool errors and target line annotations are properly handled."""
        events = [
            {"kind": "user", "content": "Inspect file_ops.py", "turn": 1},
            {
                "kind": "assistant",
                "content": "",
                "turn": 1,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "src/tools/builtin/file_ops.py", "start_line": 120, "end_line": 270}),
                        },
                    },
                    {
                        "id": "call_2",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "missing.py"}),
                        },
                    },
                ],
            },
            {
                "kind": "tool",
                "tool_call_id": "call_1",
                "name": "read_file",
                "content": "--- src/tools/builtin/file_ops.py (Lines 120-270 of 628) ---\nREAD_ONLY_ERROR = '<error>read only</error>'",
                "turn": 1,
            },
            {
                "kind": "tool",
                "tool_call_id": "call_2",
                "name": "read_file",
                "content": "[ERROR] Could not read file: missing.py not found",
                "turn": 1,
            },
        ]
        turns = reconstruct_turns_from_events(events)
        assert len(turns) == 1
        blocks = turns[0]["workGroup"]["blocks"]
        assert len(blocks) == 2

        # Block 1: read_file with line slice and <error> in code body
        b1 = blocks[0]
        assert b1["status"] == "success"
        assert "(Lines 120→270)" in b1["target"]

        # Block 2: real error
        b2 = blocks[1]
        assert b2["status"] == "error"

    @pytest.mark.parametrize("matched", [True, False])
    @pytest.mark.parametrize("tool_name", ["read_file", "run_bash_command"])
    @pytest.mark.parametrize("content, skipped", [
        ('Source code\nmarker = "[TOOL SKIPPED]"\n', False),
        ('  \n[TOOL SKIPPED] User rejected execution.', True),
    ])
    def test_reconstruct_skipped_marker_requires_prefix(self, matched, tool_name, content, skipped):
        events = []
        if matched:
            events.append({
                "kind": "assistant",
                "content": "",
                "turn": 1,
                "tool_calls": [{
                    "id": "call_marker",
                    "function": {"name": tool_name, "arguments": "{}"},
                }],
            })
        events.append({
            "kind": "tool",
            "tool_call_id": "call_marker",
            "name": tool_name,
            "content": content,
            "turn": 1,
        })

        block = reconstruct_turns_from_events(events)[0]["workGroup"]["blocks"][0]
        assert block["status"] == ("error" if skipped else "success")
        if tool_name == "run_bash_command":
            assert block["approval"]["decision"] == ("rejected" if skipped else "unknown")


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

    def test_list_sessions_chat_history_title(self, tmp_path: Path):
        citrine_dir = tmp_path / ".citrine" / "sessions"
        session_id = "20260918_100000"
        turns_dir = citrine_dir / session_id / "turns" / "turn_001"
        turns_dir.mkdir(parents=True)

        history = {
            "events": [
                {"kind": "user", "content": "How do I build a search engine with SQLite FTS5?", "turn": 1},
                {"kind": "assistant", "content": "Here is how...", "turn": 1},
            ]
        }
        (turns_dir / "chat_history.json").write_text(json.dumps(history), encoding="utf-8")

        sessions = list_sessions(tmp_path)
        assert len(sessions) == 1
        assert sessions[0]["id"] == session_id
        assert sessions[0]["title"] == "How do I build a search engine with SQLite FTS5?"
        assert sessions[0]["turn_count"] == 1

    def test_list_sessions_multi_turn_preserves_first_user_goal(self, tmp_path: Path):
        citrine_dir = tmp_path / ".citrine" / "sessions"
        session_id = "20260918_110000"
        t1_dir = citrine_dir / session_id / "turns" / "turn_2026-09-18_1100_001"
        t2_dir = citrine_dir / session_id / "turns" / "turn_2026-09-18_1101_002"
        t1_dir.mkdir(parents=True)
        t2_dir.mkdir(parents=True)

        (t1_dir / "turn.md").write_text("**User Goal:** Initial task goal\n", encoding="utf-8")
        (t2_dir / "turn.md").write_text("**User Goal:** Intermediate tool run\n", encoding="utf-8")

        cumulative_history = {
            "events": [
                {"kind": "user", "content": "Initial prompt from user", "turn": 1},
                {"kind": "assistant", "content": "Working on it...", "turn": 1},
                {"kind": "user", "content": "Follow-up question", "turn": 2},
                {"kind": "assistant", "content": "Follow-up response", "turn": 2},
            ]
        }
        (t2_dir / "chat_history.json").write_text(json.dumps(cumulative_history), encoding="utf-8")

        sessions = list_sessions(tmp_path)
        assert len(sessions) == 1
        assert sessions[0]["title"] == "Initial prompt from user"
        assert sessions[0]["turn_count"] == 2

    def test_path_traversal_protection(self, tmp_path: Path):
        with pytest.raises(ValueError):
            delete_session(tmp_path, "../../../etc/passwd")

        with pytest.raises(ValueError):
            load_session_history(tmp_path, "../hack")

    def test_list_sessions_caching(self, tmp_path: Path):
        from src.web.session_store import (
            _SESSION_TITLE_CACHE,
            clear_session_title_cache,
        )
        clear_session_title_cache()

        citrine_dir = tmp_path / ".citrine" / "sessions"
        session_id = "20260920_120000"
        turns_dir = citrine_dir / session_id / "turns" / "turn_001"
        turns_dir.mkdir(parents=True)
        (turns_dir / "turn.md").write_text("**User Goal:** Cached Rocket\n", encoding="utf-8")

        # First call populates cache
        sessions = list_sessions(tmp_path)
        assert sessions[0]["title"] == "Cached Rocket"
        assert _SESSION_TITLE_CACHE.get(session_id) == "Cached Rocket"

        # Overwrite file on disk — second call returns cached title without re-reading
        (turns_dir / "turn.md").write_text("**User Goal:** Modified Disk Goal\n", encoding="utf-8")
        sessions_cached = list_sessions(tmp_path)
        assert sessions_cached[0]["title"] == "Cached Rocket"

        # Deleting session evicts from cache
        delete_session(tmp_path, session_id)
        assert session_id not in _SESSION_TITLE_CACHE
        clear_session_title_cache()

    def test_list_sessions_immediate_active_session(self, tmp_path: Path):
        """Active session in memory appears immediately in list_sessions with prompt title before disk writes."""
        from src.web.session_store import clear_session_title_cache
        from src.web.state import ACTIVE_SESSIONS

        clear_session_title_cache()
        s_id = "20260926_immediate_test"
        mock_active = MagicMock()
        mock_active.session_id = s_id
        mock_active.session_dir = (tmp_path / ".citrine" / "sessions" / s_id)
        mock_active.turn_count = 1
        mock_active._active_task = MagicMock()
        mock_active._active_task.done.return_value = False

        from src.agents.session_log import SessionLog
        log = SessionLog()
        log.append("user", "Build a neural network from scratch in C", "2026-09-26 12:00:00", 1)
        mock_active.session_log = log
        from src.web.bridge import WebUIBridge
        mock_active.bridge = WebUIBridge()
        mock_active.bridge.seed(log.events)

        try:
            ACTIVE_SESSIONS[s_id] = mock_active

            sessions = list_sessions(tmp_path)
            assert len(sessions) == 1
            assert sessions[0]["id"] == s_id
            assert sessions[0]["title"] == "Build a neural network from scratch in C"
            assert sessions[0]["is_busy"] is True

            history = load_session_history(tmp_path, s_id)
            assert len(history) == 1
            assert history[0]["userMessage"] == "Build a neural network from scratch in C"
            assert history[0]["workGroup"]["finalized"] is False
        finally:
            ACTIVE_SESSIONS.pop(s_id, None)
            clear_session_title_cache()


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
        import re

        response = client.post("/api/sessions")
        assert response.status_code == 200
        data = response.json()
        assert "sessionId" in data
        assert re.match(r"^\d{8}_\d{6}", data["sessionId"])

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

    def test_get_system_info(self, client: TestClient):
        response = client.get("/api/system/info")
        assert response.status_code == 200
        data = response.json()
        assert "model" in data
        assert "workspace" in data
        assert "tools" in data
        assert "skills" in data
        assert "murmurs" in data
        assert len(data["murmurs"]) > 0
        assert "memory" in data
        assert "index_lines" in data["memory"]
        assert "user_lines" in data["memory"]
        assert "docs_count" in data["memory"]

    def test_get_system_state(self, client: TestClient):
        response = client.get("/api/system/state")
        assert response.status_code == 200
        data = response.json()
        assert "memory" in data
        assert "index_lines" in data["memory"]
        assert "user_lines" in data["memory"]
        assert "docs_count" in data["memory"]

    def test_websocket_session_init_includes_memory(self, client: TestClient):
        with client.websocket_connect("/ws") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "session_init"
            assert "session_id" in init_msg
            assert "commands" in init_msg
            assert "memory" in init_msg
            assert isinstance(init_msg["memory"]["index_lines"], int)
            assert isinstance(init_msg["memory"]["user_lines"], int)
            assert isinstance(init_msg["memory"]["docs_count"], int)

    def test_websocket_session_init_with_custom_session_id(self, client: TestClient):
        custom_id = "20260918_custom_123"
        with client.websocket_connect(f"/ws?session_id={custom_id}") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "session_init"
            assert init_msg["session_id"] == custom_id

    @pytest.mark.asyncio
    async def test_websocket_persists_active_task_across_disconnect(self):
        """Disconnecting a WebSocket does not cancel an active agent task; reconnecting reuses it."""
        from starlette.websockets import WebSocket, WebSocketDisconnect

        from src.web.state import ACTIVE_SESSIONS
        from src.web.ws_handler import websocket_endpoint

        session_id = "test_ws_persistence"
        turn_event = asyncio.Event()

        async def controlled_turn(*args, **kwargs):
            await turn_event.wait()

        class MockWebSocket:
            def __init__(self):
                self.headers = {"origin": "http://localhost:8000"}
                self.incoming: asyncio.Queue[dict | None] = asyncio.Queue()
                self.outgoing: asyncio.Queue[dict] = asyncio.Queue()

            async def accept(self):
                pass

            async def send_json(self, data):
                await self.outgoing.put(data)

            async def receive_json(self):
                item = await self.incoming.get()
                if item is None:
                    raise WebSocketDisconnect(code=1000)
                return item

            def disconnect(self):
                self.incoming.put_nowait(None)

        with (
            patch("src.web.session.checkpoint_mgr.create_checkpoint", return_value="dummy_sha"),
            patch("src.agents.agent_loop.ReActAgent.execute_turn", side_effect=controlled_turn),
        ):
            # 1. Connect and start a turn
            ws1 = MockWebSocket()
            task1 = asyncio.create_task(websocket_endpoint(cast(WebSocket, ws1), session_id=session_id))
            init_msg = await ws1.outgoing.get()
            assert init_msg["type"] == "session_init"
            assert init_msg["session_id"] == session_id

            await ws1.incoming.put({"type": "user_message", "content": "long task"})
            status_msg = await ws1.outgoing.get()
            assert status_msg.get("type") == "status"
            assert status_msg.get("state") == "Working"

            # 2. Client disconnects (went Home). Active session must persist in ACTIVE_SESSIONS!
            ws1.disconnect()
            await task1
            assert session_id in ACTIVE_SESSIONS
            active_session = ACTIVE_SESSIONS[session_id]
            assert active_session.is_busy is True

            # 3. Client reconnects to the session
            ws2 = MockWebSocket()
            task2 = asyncio.create_task(websocket_endpoint(cast(WebSocket, ws2), session_id=session_id))
            reconnect_init = await ws2.outgoing.get()
            assert reconnect_init["type"] == "session_init"
            assert reconnect_init["session_id"] == session_id
            assert reconnect_init.get("is_busy") is True

            assert reconnect_init["status"]["state"] == "Working"
            assert reconnect_init["turns"][-1]["userMessage"] == "long task"

            # 4. Turn finishes in background
            turn_event.set()
            received = []
            for _ in range(10):
                msg = await ws2.outgoing.get()
                received.append(msg.get("type"))
                if msg.get("type") == "turn_complete":
                    break
            assert "turn_complete" in received

            # 5. Completed detached runtimes leave the registry immediately.
            ws2.disconnect()
            await task2
            assert session_id not in ACTIVE_SESSIONS
            assert active_session.scribe is not None
            from src.web.session_store import load_presentation_snapshot
            snapshot = load_presentation_snapshot(
                active_session.scribe.session_dir.parent.parent.parent,
                session_id, active_session.session_log,
            )
            assert snapshot == active_session.bridge.snapshot()


class TestMemoryAndSystemInfoDirect:
    def test_get_memory_metrics_with_custom_dir(self, tmp_path: Path):
        mem_dir = tmp_path / ".citrine" / "memory"
        mem_dir.mkdir(parents=True)
        (mem_dir / "MEMORY.md").write_text("line 1\nline 2\nline 3\n", encoding="utf-8")
        (mem_dir / "USER.md").write_text("name: Test\ninterest: coding\n", encoding="utf-8")
        domain_dir = mem_dir / "domain"
        domain_dir.mkdir()
        (domain_dir / "topic1.md").write_text("content", encoding="utf-8")
        (domain_dir / "topic2.md").write_text("content", encoding="utf-8")

        metrics = get_memory_metrics(tmp_path)
        assert metrics["index_lines"] == 3
        assert metrics["user_lines"] == 2
        assert metrics["docs_count"] == 2

    def test_get_memory_metrics_empty(self, tmp_path: Path):
        metrics = get_memory_metrics(tmp_path)
        assert metrics["index_lines"] == 0
        assert metrics["user_lines"] == 0
        assert metrics["docs_count"] == 0

    def test_get_system_info_fallback_murmurs(self, tmp_path: Path):
        info = get_system_info(tmp_path, tmp_path)
        assert "murmurs" in info
        assert len(info["murmurs"]) > 0
        for m in info["murmurs"]:
            assert "[dim]" not in m
            assert "[/dim]" not in m


class TestWebSessionCommands:
    def test_handle_command_consolidate(self):
        from unittest.mock import MagicMock

        from src.web.session import WebSession

        sess = WebSession("test_session")
        sess.scribe = MagicMock()
        sess.bridge = MagicMock()

        handled = sess.handle_command("/consolidate")
        assert handled is True
        sess.scribe.rebuild_index.assert_called_once()
        sess.bridge.info.assert_called_once()
        assert "consolidated" in sess.bridge.info.call_args[0][0].lower()

    def test_handle_command_consolidate_alias(self):
        from unittest.mock import MagicMock

        from src.web.session import WebSession

        sess = WebSession("test_session")
        sess.scribe = MagicMock()
        sess.bridge = MagicMock()

        handled = sess.handle_command("/cons")
        assert handled is True
        sess.scribe.rebuild_index.assert_called_once()


class TestOriginValidation:
    def test_unauthorized_origin_get_rejected(self, client):
        resp = client.get("/api/system/capabilities", headers={"Origin": "https://evil.attacker.com"})
        assert resp.status_code == 403
        assert "Forbidden" in resp.json().get("detail", "")

    def test_unauthorized_origin_post_rejected(self, client):
        resp = client.post(
            "/api/system/capabilities/toggle",
            json={"name": "run_bash_command", "kind": "tool", "enabled": False},
            headers={"Origin": "https://malicious-site.io"},
        )
        assert resp.status_code == 403
        assert "Forbidden" in resp.json().get("detail", "")

    def test_unauthorized_referer_post_rejected(self, client):
        resp = client.post(
            "/api/system/capabilities/toggle",
            json={"name": "run_bash_command", "kind": "tool", "enabled": False},
            headers={"Referer": "https://malicious-site.io/attack"},
        )
        assert resp.status_code == 403
        assert "Forbidden" in resp.json().get("detail", "")

    def test_null_origin_rejected(self, client):
        resp = client.post(
            "/api/system/capabilities/toggle",
            json={"name": "run_bash_command", "kind": "tool", "enabled": False},
            headers={"Origin": "null"},
        )
        assert resp.status_code == 403

    def test_authorized_origin_allowed(self, client):
        resp = client.get("/api/system/capabilities", headers={"Origin": "http://localhost:8000"})
        assert resp.status_code == 200

    def test_sec_fetch_site_cross_site_post_rejected(self, client):
        # Browser request with Sec-Fetch-Site: cross-site even if Referer/Origin are stripped
        resp = client.post(
            "/api/system/capabilities/toggle",
            json={"name": "run_bash_command", "kind": "tool", "enabled": False},
            headers={"sec-fetch-site": "cross-site"},
        )
        assert resp.status_code == 403
        assert "Forbidden" in resp.json().get("detail", "")





class TestFinalAnswerProjectionConsistency:
    """Reload and live projections must agree with what the agent loop delivered."""

    def test_reconstruct_uses_cleaned_text_and_extracted_next_steps(self):
        events = [
            {"kind": "user", "content": "Hi", "turn": 1},
            {
                "kind": "assistant",
                "content": "",
                "turn": 1,
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "final_answer",
                        "arguments": json.dumps({
                            "content": 'Refactoring complete.\n\nnext_steps = ["Review diffs", "Run tests"]',
                        }),
                    },
                }],
            },
            {"kind": "tool", "content": "Final answer delivered to the user.",
             "turn": 1, "name": "final_answer", "tool_call_id": "call_1"},
            {"kind": "assistant", "content": "Refactoring complete.", "turn": 1},
        ]

        response = reconstruct_turns_from_events(events)[0]["response"]
        assert response["content"] == "Refactoring complete."
        assert response["nextSteps"] == ["Review diffs", "Run tests"]

    def test_reconstruct_falls_back_to_streamed_text_for_empty_content(self):
        events = [
            {"kind": "user", "content": "Hi", "turn": 1},
            {
                "kind": "assistant",
                "content": "Streamed answer.",
                "turn": 1,
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "final_answer",
                                 "arguments": json.dumps({"content": "", "next_steps": ["Go"]})},
                }],
            },
        ]

        response = reconstruct_turns_from_events(events)[0]["response"]
        assert response["content"] == "Streamed answer."
        assert response["nextSteps"] == ["Go"]

    @staticmethod
    def _snapshot_with_agent_block(text: str, response: str):
        from src.web.reconstruction import PresentationSnapshot

        snap = PresentationSnapshot()
        snap.apply({"type": "turn_start", "turn_number": 1})
        snap.apply({"type": "block_start", "kind": "agent", "title": "m", "style": "cyan"})
        snap.apply({"type": "chunk", "text": text})
        snap.apply({"type": "block_end"})
        snap.apply({"type": "turn_response", "content": response, "title": "m", "next_steps": []})
        return snap.turns[0]["workGroup"]["blocks"]

    def test_snapshot_keeps_commentary_that_merely_mentions_final_answer(self):
        blocks = self._snapshot_with_agent_block(
            "I'll call final_answer once the tests pass.", "All green."
        )
        assert [b["content"] for b in blocks] == ["I'll call final_answer once the tests pass."]

    def test_snapshot_drops_exact_duplicate_of_response(self):
        assert self._snapshot_with_agent_block("All green.", "All green.") == []

    def test_snapshot_drops_leaked_final_answer_wrapper(self):
        leaked = '```final_answer\n{"content": "All green."}\n```'
        assert self._snapshot_with_agent_block(leaked, "All green.") == []


class TestSingleStoredFinalResponse:
    def test_reconstruct_carries_tps_from_the_final_answer_event(self):
        events = [
            {"kind": "user", "content": "Hi", "turn": 1},
            {
                "kind": "assistant",
                "content": "",
                "turn": 1,
                "tps": 42.5,
                "tool_calls": [{
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "final_answer",
                                 "arguments": json.dumps({"content": "Done.", "next_steps": ["Go"]})},
                }],
            },
            {"kind": "tool", "content": "Final answer delivered to the user.",
             "turn": 1, "name": "final_answer", "tool_call_id": "c1"},
        ]

        response = reconstruct_turns_from_events(events)[0]["response"]
        assert response == {"content": "Done.", "title": "Agent", "nextSteps": ["Go"], "tps": 42.5}
