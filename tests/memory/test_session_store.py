# Citrine
# tests/memory/test_session_store.py
# Purpose: Regression and unit tests for src.memory.session_store (SSOT).

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from src.memory.session_store import (
    _SESSION_TITLE_CACHE,
    PersistedEvent,
    SessionMetadata,
    clear_session_title_cache,
    format_session_title,
    generate_session_id,
    list_disk_sessions,
    load_session_log,
    relative_time,
    set_session_title,
)


def test_generate_session_id():
    # 1. Default generates valid timestamp format
    s_id = generate_session_id()
    assert re.match(r"^\d{8}_\d{6}$", s_id)

    # 2. Explicit datetime
    fixed = datetime(2026, 10, 13, 5, 30, 45)
    assert generate_session_id(now=fixed) == "20261013_053045"

    # 3. Suffix support
    assert generate_session_id(now=fixed, suffix="preview") == "20261013_053045_preview"
    assert generate_session_id(now=fixed, suffix="_abc_") == "20261013_053045_abc"
    assert generate_session_id(now=fixed, suffix="") == "20261013_053045"
    assert generate_session_id(now=fixed, suffix=7) == "20261013_053045_7"


def test_generate_session_id_collision_guard(tmp_path: Path):
    fixed = datetime(2026, 10, 13, 5, 30, 45)
    base = "20261013_053045"

    # Free ID is returned untouched and the predicate sees the exact candidate
    seen: list[str] = []
    assert generate_session_id(now=fixed, is_taken=lambda s: seen.append(s) or False) == base
    assert seen == [base]

    # Taken ID gets a random hex suffix that still parses as a session timestamp
    taken = generate_session_id(now=fixed, is_taken=lambda s: s == base)
    assert re.match(rf"^{base}_[0-9a-f]{{32}}$", taken)
    assert relative_time(taken) != taken

    # Disk-backed predicate (TUI / WebSession usage)
    sessions_dir = tmp_path / ".citrine" / "sessions"
    (sessions_dir / base).mkdir(parents=True)
    on_disk = generate_session_id(now=fixed, is_taken=lambda s: (sessions_dir / s).exists())
    assert on_disk != base
    assert on_disk.startswith(f"{base}_")


def test_relative_time_formatting():
    assert relative_time("invalid_timestamp") == "invalid_timestamp"
    # Format YYYYMMDD_HHMMSS
    res = relative_time("20260101_120000")
    assert isinstance(res, str)

    # Suffixed session ID is properly parsed
    now = datetime.now()
    now_id_suffixed = generate_session_id(now=now, suffix="preview")
    assert relative_time(now_id_suffixed) == "just now"

    # Slight negative clock skew / future timestamps safely clamped
    future_id = generate_session_id(now=now + timedelta(seconds=10))
    assert relative_time(future_id) == "just now"


def test_clear_session_title_cache():
    _SESSION_TITLE_CACHE["test_sess"] = "Test Title"
    assert "test_sess" in _SESSION_TITLE_CACHE
    clear_session_title_cache()
    assert "test_sess" not in _SESSION_TITLE_CACHE


def test_format_session_title():
    # Whitespace normalization
    assert format_session_title("   hello   \n\t  world  ") == "hello world"

    # Empty and whitespace-only rejection
    assert format_session_title("") is None
    assert format_session_title("   \n\t ") is None
    assert format_session_title(None) is None  # type: ignore[arg-type]

    # Default placeholder rejection (case-insensitive)
    assert format_session_title("chat") is None
    assert format_session_title("Chat") is None
    assert format_session_title("CHAT") is None
    assert format_session_title("  chat  ") is None

    # Length truncation at default 60 chars
    short_text = "Short title"
    assert format_session_title(short_text) == "Short title"

    exact_60 = "a" * 60
    assert format_session_title(exact_60) == exact_60

    over_60 = "a" * 65
    assert format_session_title(over_60) == ("a" * 60) + "…"

    # Custom max_length truncation
    assert format_session_title("Hello Citrine Agent", max_length=10) == "Hello Citr…"


def test_set_session_title():
    clear_session_title_cache()

    # Invalid title is rejected and returns None
    assert set_session_title("sess_1", "   chat   ") is None
    assert "sess_1" not in _SESSION_TITLE_CACHE

    # Valid title sets cache and returns formatted string
    result = set_session_title("sess_1", "  Initial User Query  ")
    assert result == "Initial User Query"
    assert _SESSION_TITLE_CACHE["sess_1"] == "Initial User Query"

    # Subsequent call with force=False preserves initial title in cache
    result2 = set_session_title("sess_1", "Second User Query", force=False)
    assert result2 == "Second User Query"
    assert _SESSION_TITLE_CACHE["sess_1"] == "Initial User Query"

    # Subsequent call with force=True updates cache
    result3 = set_session_title("sess_1", "Updated User Query", force=True)
    assert result3 == "Updated User Query"
    assert _SESSION_TITLE_CACHE["sess_1"] == "Updated User Query"

    # Session ID whose cached title is the raw ID itself gets updated even without force
    _SESSION_TITLE_CACHE["sess_2"] = "sess_2"
    result4 = set_session_title("sess_2", "Discovered Title")
    assert result4 == "Discovered Title"
    assert _SESSION_TITLE_CACHE["sess_2"] == "Discovered Title"

    # Facade re-exports match canonical symbols
    from src.memory import format_session_title as mem_fmt
    from src.memory import set_session_title as mem_set
    from src.web.session_store import format_session_title as web_fmt
    from src.web.session_store import set_session_title as web_set

    assert mem_fmt is format_session_title
    assert mem_set is set_session_title
    assert web_fmt is format_session_title
    assert web_set is set_session_title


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


def test_session_metadata_contract():
    meta = SessionMetadata(
        id="20261001_150000",
        title="Test Session",
        relative_time="just now",
        turn_count=2,
        created_at="2026-10-01T15:00:00",
        is_busy=False,
    )
    # Attribute access
    assert meta.id == "20261001_150000"
    assert meta.title == "Test Session"
    assert meta.turn_count == 2
    assert not meta.is_busy

    # Dict access
    assert meta["id"] == "20261001_150000"
    assert meta["title"] == "Test Session"
    assert meta.get("turn_count") == 2
    assert "created_at" in meta

    # Mutation
    meta.is_busy = True
    assert meta.is_busy
    assert meta["is_busy"]

    # Mutate via dict key assignment
    meta["title"] = "Updated Title"
    assert meta["title"] == "Updated Title"
    assert meta.title == "Updated Title"

    # Dict unpacking and conversion
    d = meta.to_dict()
    assert d["id"] == "20261001_150000"
    assert d["is_busy"] is True
    assert dict(meta)["title"] == "Updated Title"

    # Unpacking via dict / to_dict
    def receiver(**kwargs):
        return kwargs["id"]

    assert receiver(**dict(meta)) == "20261001_150000"
    assert receiver(**meta.to_dict()) == "20261001_150000"


def test_persisted_event_contract():
    from src.core.schemas import TurnEvent

    ev = PersistedEvent(
        kind="assistant",
        content="Thinking...",
        timestamp="2026-10-01T15:00:00Z",
        turn=1,
        tool_calls=[{"id": "c1", "type": "function", "function": {"name": "bash", "arguments": "{}"}}],
        elapsed_ms=100,
    )
    assert ev.kind == "assistant"
    assert ev["kind"] == "assistant"
    assert ev.get("turn") == 1

    # to_turn_event conversion
    turn_ev = ev.to_turn_event()
    assert isinstance(turn_ev, TurnEvent)
    assert turn_ev.kind == "assistant"
    assert turn_ev.content == "Thinking..."

    # from_turn_event conversion
    ev_back = PersistedEvent.from_turn_event(turn_ev)
    assert ev_back.kind == "assistant"
    assert ev_back.tool_calls is not None
    assert ev_back.tool_calls[0]["type"] == "function"

    # to_dict excludes None
    d = ev.to_dict()
    assert "thinking" not in d
    assert d["turn"] == 1


def test_persisted_session_persistence_roundtrip(tmp_path: Path):
    from src.memory.session_store import (
        PersistedSessionHistory,
        load_persisted_session,
        save_persisted_session,
    )

    history_file = tmp_path / "sessions" / "test_sess" / "turns" / "turn_001" / "chat_history.json"
    events = [
        PersistedEvent(kind="user", content="Hello", turn=1, timestamp="2026-10-01T10:00:00Z"),
        PersistedEvent(kind="assistant", content="Hi!", turn=1, timestamp="2026-10-01T10:00:01Z"),
    ]
    history = PersistedSessionHistory(schema_version=2, events=events)
    save_persisted_session(history_file, history)

    loaded = load_persisted_session(history_file)
    assert loaded is not None
    assert loaded.schema_version == 2
    assert len(loaded.events) == 2
    assert loaded.events[0].kind == "user"
    assert loaded.events[0].content == "Hello"
    assert loaded.events[1].content == "Hi!"

    # Non-existent file
    assert load_persisted_session(tmp_path / "missing.json") is None

    # Corrupt file
    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("not json content", encoding="utf-8")
    assert load_persisted_session(corrupt_file) is None


def test_migrate_persisted_events_v1():
    from src.memory.session_store import migrate_persisted_events

    v1_data = [
        {
            "role": "user",
            "content": "What is the status?",
            "timestamp": "2026-10-01T10:00:00Z",
            "turn": 1,
        },
        {
            "role": "user",
            "content": "<system_notice>\nWarning: context limit nearing\n</system_notice>",
            "timestamp": "2026-10-01T10:00:01Z",
            "turn": 1,
        },
        {
            "role": "assistant",
            "content": "[Metadata: Time=2026-10-01 10:00:02 | Turn=1]\nRunning tool.",
            "tool_calls": [{"id": "call_123", "function": {"name": "run_bash", "arguments": "{}"}}],
            "timestamp": "2026-10-01T10:00:02Z",
            "turn": 1,
        },
        {
            "role": "tool",
            "name": "run_bash",
            "content": "<tool_result>\nsuccess output\n</tool_result>",
            "tool_call_id": "call_123",
            "timestamp": "2026-10-01T10:00:03Z",
            "turn": 1,
        },
    ]

    events = migrate_persisted_events(v1_data)
    assert len(events) == 4
    assert events[0].kind == "user"
    assert events[0].content == "What is the status?"
    assert events[1].kind == "system_notice"
    assert events[1].content == "Warning: context limit nearing"
    assert events[2].kind == "assistant"
    assert events[2].content == "Running tool."
    assert events[2].tool_calls is not None
    assert events[2].tool_calls[0]["type"] == "function"
    assert events[3].kind == "tool"
    assert events[3].content == "success output"


def test_migrate_persisted_events_malformed_tolerance():
    from src.memory.session_store import migrate_persisted_events

    corrupted_data = [
        "not a dict",
        {"role": "unknown_role", "content": "weird"},
        {"role": "user"},
        {"role": "tool", "content": 12345},
    ]
    events = migrate_persisted_events(corrupted_data)
    assert len(events) == 3
    assert events[0].kind == "user"
    assert events[0].content == "weird"
    assert events[1].kind == "user"
    assert events[1].content == ""
    assert events[2].kind == "tool"
    assert events[2].content == "12345"

    assert migrate_persisted_events(None) == []
    assert migrate_persisted_events({}) == []
    assert migrate_persisted_events("invalid string") == []


def test_list_disk_sessions_v1_legacy_support(tmp_path: Path):
    session_id = "20261001_160000"
    session_dir = tmp_path / ".citrine" / "sessions" / session_id
    turn_dir = session_dir / "turns" / "turn_001"
    turn_dir.mkdir(parents=True, exist_ok=True)

    v1_history = [
        {"role": "user", "content": "Legacy migration test prompt"}
    ]
    (turn_dir / "chat_history.json").write_text(json.dumps(v1_history), encoding="utf-8")

    clear_session_title_cache()
    sessions = list_disk_sessions(tmp_path)
    assert len(sessions) == 1
    assert isinstance(sessions[0], SessionMetadata)
    assert sessions[0].id == session_id
    assert sessions[0].title == "Legacy migration test prompt"


def test_migrate_persisted_events_preserves_dict_arg_tool_calls_null_content_and_v1_turns():
    """Migration must preserve dict-arg / missing-ID tool calls, null content, and legacy v1 turn numbers."""
    from src.agents.session_log import SessionLog
    from src.memory.session_store import migrate_persisted_events

    v2_data = {
        "schema_version": 2,
        "events": [
            {"kind": "user", "content": "Inspect foo.py", "turn": 1},
            {
                "kind": "assistant",
                "content": None,
                "turn": 1,
                "tool_calls": [
                    {"id": None, "function": {"name": "read_file", "arguments": {"path": "foo.py"}}}
                ],
            },
            {
                "kind": "tool",
                "tool_call_id": "call_0",
                "name": "read_file",
                "content": "ok",
                "turn": 1,
            },
        ],
    }

    persisted = migrate_persisted_events(v2_data)
    log = SessionLog([e.to_turn_event() for e in persisted])
    asst_events = [e for e in log.events if e.kind == "assistant"]
    assert len(asst_events) == 1
    assert asst_events[0].content == ""
    assert asst_events[0].tool_calls is not None
    assert asst_events[0].tool_calls[0]["id"] == "call_0"
    assert json.loads(asst_events[0].tool_calls[0]["function"]["arguments"]) == {"path": "foo.py"}

    req_msgs = log.to_request("sys", 8000, 1500)
    roles = [m["role"] for m in req_msgs]
    assert roles == ["system", "user", "assistant", "tool"]

    v1_no_turn = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": None},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "reply"},
    ]
    v1_events = migrate_persisted_events(v1_no_turn)
    assert [e.turn for e in v1_events] == [1, 1, 2, 2]
    assert v1_events[1].content == ""



