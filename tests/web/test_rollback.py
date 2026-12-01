# Citrine
# tests/web/test_rollback.py
# Purpose: Tests for WebSession rollback, REST rollback endpoint, and /undo command.

from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from src.web.server import ACTIVE_SESSIONS, app
from src.web.session import WebSession


@pytest.fixture
def client():
    return TestClient(app)


@pytest.mark.asyncio
async def test_websession_rollback_turn(tmp_path: Path):
    session = WebSession(session_id="test_roll_01")
    queue = session.bridge.subscribe()
    session.turn_count = 3

    # Populate session log with turns 1, 2, 3
    session.session_log.append("user", "prompt 1", "2026-09-23 10:00:00", 1)
    session.session_log.append("assistant", "answer 1", "2026-09-23 10:00:05", 1)
    session.session_log.append("user", "prompt 2", "2026-09-23 10:01:00", 2)
    session.session_log.append("assistant", "answer 2", "2026-09-23 10:01:05", 2)
    session.session_log.append("user", "prompt 3", "2026-09-23 10:02:00", 3)
    session.session_log.append("assistant", "answer 3", "2026-09-23 10:02:05", 3)

    with patch("src.web.session.checkpoint_mgr.rollback_to_checkpoint", return_value=["test.py"]):
        res = await session.rollback_turn(target_turn=2)

    assert res["success"] is True
    assert res["target_turn"] == 2
    assert res["reverted_files"] == ["test.py"]
    assert session.turn_count == 1  # max(1, 2 - 1)

    # Events for turns >= 2 must be removed, turn 1 must remain
    assert len(session.session_log.events) == 2
    assert all(e.turn == 1 for e in session.session_log.events)

    # Verify bridge event was emitted
    event = queue.get_nowait()
    session.bridge.unsubscribe(queue)
    assert event is not None
    assert event["type"] == "turn_rollback"
    assert event["target_turn"] == 2


@pytest.mark.asyncio
async def test_websession_undo_command():
    session = WebSession(session_id="test_roll_undo")
    session.turn_count = 2
    session.session_log.append("user", "prompt 1", "2026-09-23 10:00:00", 1)
    session.session_log.append("user", "prompt 2", "2026-09-23 10:01:00", 2)

    with patch("src.web.session.checkpoint_mgr.rollback_to_checkpoint", return_value=["file.txt"]):
        handled = await session.handle_command("/undo")

    assert handled is True
    assert len(session.session_log.events) == 1
    assert session.session_log.events[0].turn == 1
    assert session.turn_count == 1


def test_rest_rollback_active_session(client):
    session_id = "test_roll_api_active"
    sess = WebSession(session_id=session_id)
    sess.turn_count = 2
    sess.session_log.append("user", "msg 1", "2026-09-23 10:00:00", 1)
    sess.session_log.append("user", "msg 2", "2026-09-23 10:01:00", 2)

    ACTIVE_SESSIONS[session_id] = sess
    try:
        with patch("src.web.session.checkpoint_mgr.rollback_to_checkpoint", return_value=["a.txt"]):
            response = client.post(
                f"/api/sessions/{session_id}/rollback",
                json={"turn_number": 2},
            )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["target_turn"] == 2
        assert data["reverted_files"] == ["a.txt"]
    finally:
        ACTIVE_SESSIONS.pop(session_id, None)


def test_websocket_rollback_turn(client):
    session_id = "test_roll_ws"
    with (
        patch("src.web.session.checkpoint_mgr.create_checkpoint", return_value="dummy_sha"),
        patch("src.web.session.checkpoint_mgr.rollback_to_checkpoint", return_value=["reverted.py"]),
        client.websocket_connect(f"/ws?session_id={session_id}") as ws,
    ):
        init_msg = ws.receive_json()
        assert init_msg["type"] == "session_init"

        # Send rollback_turn
        ws.send_json({"type": "rollback_turn", "turn_number": 1})

        # Check that turn_rollback event is received
        rollback_msg = ws.receive_json()
        assert rollback_msg["type"] == "turn_rollback"
        assert rollback_msg["target_turn"] == 1
        assert rollback_msg["reverted_files"] == ["reverted.py"]


@pytest.mark.asyncio
async def test_websession_rollback_turn_awaits_active_task_and_purges_fts(tmp_path: Path):
    """Rolling back during an active turn must abort and await it before pruning disk/FTS."""
    import asyncio

    from src.memory.memory_scribe import MemoryScribe

    session_id = "test_roll_race"
    session = WebSession(session_id=session_id)
    scribe = MemoryScribe(tmp_path, session_id)
    session.scribe = scribe
    session.turn_count = 1
    session.session_log.append("user", "turn one prompt", "2026-09-23 10:00:00", 1)
    session.session_log.append("assistant", "turn one answer", "2026-09-23 10:00:05", 1)

    turn1_dir = scribe.create_turn_context("tid_turn_1")
    await scribe.write_turn(turn1_dir, "tid_turn_1", "turn one prompt", session.session_log)

    async def in_flight_turn():
        session.turn_count = 2
        session.session_log.append("user", "aborteduniquequery", "2026-09-23 10:01:00", 2)
        turn2_dir = scribe.create_turn_context("tid_turn_2")
        try:
            await asyncio.sleep(10)
        finally:
            await scribe.write_turn(turn2_dir, "tid_turn_2", "aborteduniquequery", session.session_log)

    session._active_task = asyncio.create_task(in_flight_turn())
    await asyncio.sleep(0)

    with (
        patch("src.web.session.WORKSPACE_ROOT", tmp_path),
        patch("src.web.session.checkpoint_mgr.rollback_to_checkpoint", return_value=[]),
    ):
        res = await session.rollback_turn(target_turn=2)

    assert session._active_task is None or session._active_task.done()
    assert len(res["turns"]) == 1
    assert res["turns"][0]["turnNumber"] == 1
    assert list(scribe.turns_dir.glob("turn_*")) == [turn1_dir]
    assert all(e.turn == 1 for e in session.session_log.events)

    search_res = await scribe.db.search_turns("aborteduniquequery")
    assert search_res.results == []

