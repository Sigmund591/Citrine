# Citrine v0.5.0
# tests/memory/test_session_store.py
# Purpose: Regression and unit tests for src.memory.session_store (SSOT).

import json
from pathlib import Path

from src.memory.session_store import (
    _SESSION_TITLE_CACHE,
    clear_session_title_cache,
    list_disk_sessions,
    load_session_log,
    relative_time,
)


def test_relative_time_formatting():
    assert relative_time("invalid_timestamp") == "invalid_timestamp"
    # Format YYYYMMDD_HHMMSS
    res = relative_time("20260101_120000")
    assert isinstance(res, str)


def test_clear_session_title_cache():
    _SESSION_TITLE_CACHE["test_sess"] = "Test Title"
    assert "test_sess" in _SESSION_TITLE_CACHE
    clear_session_title_cache()
    assert "test_sess" not in _SESSION_TITLE_CACHE


def test_list_disk_sessions_empty(tmp_path: Path):
    sessions = list_disk_sessions(tmp_path)
    assert sessions == []


def test_list_disk_sessions_and_load_log(tmp_path: Path):
    session_id = "20261001_120000"
    session_dir = tmp_path / ".citrine" / "sessions" / session_id
    turn_dir = session_dir / "turns" / "turn_001"
    turn_dir.mkdir(parents=True, exist_ok=True)

    chat_history_file = turn_dir / "chat_history.json"
    history_data = {
        "schema_version": 2,
        "events": [
            {"kind": "user", "content": "Hello Citrine agent!", "timestamp": "2026-10-01T12:00:00Z", "turn": 1}
        ]
    }
    chat_history_file.write_text(json.dumps(history_data), encoding="utf-8")

    clear_session_title_cache()
    sessions = list_disk_sessions(tmp_path)
    assert len(sessions) == 1
    assert sessions[0]["id"] == session_id
    assert sessions[0]["title"] == "Hello Citrine agent!"
    assert sessions[0]["turn_count"] == 1

    s_log = load_session_log(tmp_path, session_id)
    assert s_log is not None
    assert len(s_log.events) == 1
    assert s_log.events[0].content == "Hello Citrine agent!"


def test_list_disk_sessions_fallback_turn_md(tmp_path: Path):
    session_id = "20261001_130000"
    session_dir = tmp_path / ".citrine" / "sessions" / session_id
    turn_dir = session_dir / "turns" / "turn_001"
    turn_dir.mkdir(parents=True, exist_ok=True)

    turn_md = turn_dir / "turn.md"
    turn_md.write_text("# Turn 1\n**User Goal:** Refactor session storage subsystem\n", encoding="utf-8")

    clear_session_title_cache()
    sessions = list_disk_sessions(tmp_path)
    assert len(sessions) == 1
    assert sessions[0]["title"] == "Refactor session storage subsystem"


def test_load_session_log_path_traversal_rejection(tmp_path: Path):
    import pytest

    with pytest.raises(ValueError, match="Invalid session ID format"):
        load_session_log(tmp_path, "../outside_session")


def test_presentation_snapshot_save_and_load(tmp_path: Path):
    from types import SimpleNamespace

    from src.memory.session_store import (
        load_presentation_snapshot,
        save_presentation_snapshot,
    )

    session_id = "20261001_140000"
    session_dir = tmp_path / ".citrine" / "sessions" / session_id
    session_dir.mkdir(parents=True, exist_ok=True)

    dummy_log = SimpleNamespace(to_disk=lambda: {"events": [{"turn": 1, "kind": "user"}]})
    valid_snapshot = {
        "seq": 1,
        "turns": [
            {
                "turnNumber": 1,
                "userMessage": "hello",
                "response": "world",
                "workGroup": {"blocks": []},
            }
        ],
        "skill": "core",
        "status": {"state": "idle", "tps": 25.0, "ctxPct": 10.0},
        "tool_budget": {"used": 1, "total": 15},
    }

    save_presentation_snapshot(tmp_path, session_id, dummy_log, valid_snapshot)
    loaded = load_presentation_snapshot(tmp_path, session_id, dummy_log)
    assert loaded == valid_snapshot

    # History digest mismatch returns None
    modified_log = SimpleNamespace(to_disk=lambda: {"events": [{"turn": 2, "kind": "assistant"}]})
    assert load_presentation_snapshot(tmp_path, session_id, modified_log) is None

