# Citrine
# tests/memory/test_rollback.py
# Purpose: Unit tests for canonical rollback engine and scratchpad scrubbing.

from pathlib import Path
from unittest.mock import patch

import orjson

from src.agents.session_log import SessionLog
from src.memory.memory_scribe import MemoryScribe
from src.memory.rollback import rollback_turn_state


def test_clear_scratchpad_existing(tmp_path: Path):
    scribe = MemoryScribe(tmp_path, "session_sp_01")
    scribe.session_dir.mkdir(parents=True, exist_ok=True)
    sp_path = scribe.scratchpad_path
    sp_path.write_text("# Active Hypothesis\nTesting scratchpad clearing.", encoding="utf-8")

    assert sp_path.read_text(encoding="utf-8") != ""
    scribe.clear_scratchpad()
    assert sp_path.read_text(encoding="utf-8") == ""


def test_clear_scratchpad_nonexistent(tmp_path: Path):
    scribe = MemoryScribe(tmp_path, "session_sp_02")
    # session_dir does not exist yet
    scribe.clear_scratchpad()
    assert not scribe.scratchpad_path.exists()


def test_rollback_turn_state_online(tmp_path: Path):
    session_id = "test_online_rollback"
    sessions_dir = tmp_path / ".citrine" / "sessions" / session_id
    turns_dir = sessions_dir / "turns"
    turn1_dir = turns_dir / "turn_2026-09-30_100000_1"
    turn2_dir = turns_dir / "turn_2026-09-30_100100_2"
    turn1_dir.mkdir(parents=True)
    turn2_dir.mkdir(parents=True)

    # Turn 1 log (only turn 1 events)
    log1 = SessionLog()
    log1.append("user", "goal 1", "2026-09-30T10:00:00", 1)
    log1.append("assistant", "answer 1", "2026-09-30T10:00:05", 1)
    (turn1_dir / "chat_history.json").write_bytes(orjson.dumps(log1.to_disk()))

    # Full in-memory session log (turns 1 and 2)
    session_log = SessionLog()
    session_log.append("user", "goal 1", "2026-09-30T10:00:00", 1)
    session_log.append("assistant", "answer 1", "2026-09-30T10:00:05", 1)
    session_log.append("user", "goal 2", "2026-09-30T10:01:00", 2)
    session_log.append("assistant", "answer 2", "2026-09-30T10:01:05", 2)
    (turn2_dir / "chat_history.json").write_bytes(orjson.dumps(session_log.to_disk()))

    with patch("src.memory.rollback.checkpoint_mgr.rollback_to_checkpoint", return_value=["file_a.py"]):
        res = rollback_turn_state(
            workspace_root=tmp_path,
            session_id=session_id,
            target_turn=2,
            session_log=session_log,
        )

    assert res["success"] is True
    assert res["target_turn"] == 2
    assert res["reverted_files"] == ["file_a.py"]
    assert len(res["turns"]) == 1
    assert res["turns"][0] == turn1_dir.name

    # Check turn 2 was pruned from disk
    assert not turn2_dir.exists()
    assert turn1_dir.exists()

    # Check in-memory session log was truncated
    assert len(session_log.events) == 2
    assert all(e.turn == 1 for e in session_log.events)

    # Check chat_history.json in turn 1 was reserialized
    turn1_ch = orjson.loads((turn1_dir / "chat_history.json").read_bytes())
    assert len(turn1_ch["events"]) == 2


def test_rollback_turn_state_offline(tmp_path: Path):
    session_id = "test_offline_rollback"
    sessions_dir = tmp_path / ".citrine" / "sessions" / session_id
    turns_dir = sessions_dir / "turns"
    turn1_dir = turns_dir / "turn_1"
    turn2_dir = turns_dir / "turn_2"
    turn1_dir.mkdir(parents=True)
    turn2_dir.mkdir(parents=True)

    data1 = {
        "schema_version": 2,
        "events": [
            {"turn": 1, "kind": "user", "content": "t1"},
        ],
    }
    data2 = {
        "schema_version": 2,
        "events": [
            {"turn": 1, "kind": "user", "content": "t1"},
            {"turn": 2, "kind": "user", "content": "t2"},
        ],
    }
    (turn1_dir / "chat_history.json").write_bytes(orjson.dumps(data1))
    (turn2_dir / "chat_history.json").write_bytes(orjson.dumps(data2))

    with patch("src.memory.rollback.checkpoint_mgr.rollback_to_checkpoint", return_value=[]):
        res = rollback_turn_state(
            workspace_root=tmp_path,
            session_id=session_id,
            target_turn=2,
            session_log=None,
        )

    assert res["success"] is True
    assert not turn2_dir.exists()
    assert turn1_dir.exists()

    # Check chat_history.json on disk was truncated
    truncated = orjson.loads((turn1_dir / "chat_history.json").read_bytes())
    assert len(truncated["events"]) == 1
    assert truncated["events"][0]["turn"] == 1


def test_rollback_resets_scratchpad_on_turn_one(tmp_path: Path):
    session_id = "test_sp_reset"
    scribe = MemoryScribe(tmp_path, session_id)
    scribe.session_dir.mkdir(parents=True, exist_ok=True)
    scribe.scratchpad_path.write_text("Old Hypothesis", encoding="utf-8")

    with patch("src.memory.rollback.checkpoint_mgr.rollback_to_checkpoint", return_value=[]):
        rollback_turn_state(
            workspace_root=tmp_path,
            session_id=session_id,
            target_turn=1,
            scribe=scribe,
        )

    assert scribe.scratchpad_path.read_text(encoding="utf-8") == ""


def test_rollback_preserves_scratchpad_on_turn_two(tmp_path: Path):
    session_id = "test_sp_preserve"
    scribe = MemoryScribe(tmp_path, session_id)
    scribe.session_dir.mkdir(parents=True, exist_ok=True)
    scribe.scratchpad_path.write_text("Preserved Hypothesis", encoding="utf-8")

    with patch("src.memory.rollback.checkpoint_mgr.rollback_to_checkpoint", return_value=[]):
        rollback_turn_state(
            workspace_root=tmp_path,
            session_id=session_id,
            target_turn=2,
            scribe=scribe,
        )

    assert scribe.scratchpad_path.read_text(encoding="utf-8") == "Preserved Hypothesis"


def test_rollback_prunes_directory_by_suffix_fallback(tmp_path: Path):
    session_id = "test_fallback_prune"
    sessions_dir = tmp_path / ".citrine" / "sessions" / session_id
    turns_dir = sessions_dir / "turns"
    turn1_dir = turns_dir / "turn_2026-09-30_100000_1"
    turn2_dir = turns_dir / "turn_2026-09-30_100100_2"
    turn1_dir.mkdir(parents=True)
    turn2_dir.mkdir(parents=True)
    # Neither directory has chat_history.json

    with patch("src.memory.rollback.checkpoint_mgr.rollback_to_checkpoint", return_value=[]):
        res = rollback_turn_state(
            workspace_root=tmp_path,
            session_id=session_id,
            target_turn=2,
        )

    assert res["success"] is True
    assert not turn2_dir.exists()
    assert turn1_dir.exists()


def test_resolve_undo_target():
    from src.memory.rollback import resolve_undo_target

    # Direct numeric arguments
    assert resolve_undo_target("3") == 3
    assert resolve_undo_target("  5  ") == 5
    assert resolve_undo_target("2 extra text") == 2
    assert resolve_undo_target("0") == 1  # clamped to >= 1

    # Populated session log
    log = SessionLog()
    log.append("user", "turn 1", "2026-10-15 12:00:00", 1)
    log.append("user", "turn 2", "2026-10-15 12:01:00", 2)
    log.append("user", "turn 3", "2026-10-15 12:02:00", 3)

    assert resolve_undo_target("", session_log=log, current_turn=4) == 3
    assert resolve_undo_target("not_a_number", session_log=log, current_turn=4) == 3

    # Empty session log falls back to current_turn
    empty_log = SessionLog()
    assert resolve_undo_target("", session_log=empty_log, current_turn=2) == 2
    assert resolve_undo_target("", session_log=None, current_turn=5) == 5
