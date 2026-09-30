# Citrine v0.5.0
# tests/web/test_abort.py
# Purpose: Unit and integration tests for WebSession abort semantics and event cleanliness.

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from starlette.testclient import TestClient

from src.web.server import app
from src.web.session import WebSession


@pytest.fixture
def client():
    from src.web.state import ACTIVE_SESSIONS

    with patch("src.web.state.SERVER_CLOSING", False), patch("src.web.server._prewarm_tts"):
        with TestClient(app) as client:
            yield client
        assert not ACTIVE_SESSIONS


@pytest.mark.asyncio
async def test_web_session_abort_active_task_emits_single_warning(tmp_path):
    """Empirically verify that aborting an in-flight turn produces exactly one warning notice,
    followed by status Idle and turn_complete, with zero duplicate notices."""
    session = WebSession(session_id="test_abort_single")
    queue = session.bridge.subscribe()
    session.agent = AsyncMock()

    # Simulate an agent turn that waits until cancelled
    async def slow_turn(*args, **kwargs):
        await asyncio.sleep(10)

    session.agent.execute_turn.side_effect = slow_turn

    with (
        patch("src.web.session.checkpoint_mgr.create_checkpoint", return_value="sha1"),
        patch("src.web.session.WORKSPACE_ROOT", tmp_path),
    ):
        task = asyncio.create_task(session.submit_message("hello"))
        session._active_task = task
        # Let the task begin running
        await asyncio.sleep(0.01)

        # User clicks Abort
        session.abort()

        # Task must terminate with CancelledError
        with pytest.raises(asyncio.CancelledError):
            await task

    # Collect all emitted bridge events
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    session.bridge.unsubscribe(queue)

    # Filter notices
    notices = [e for e in events if e.get("type") == "notice"]
    assert len(notices) == 1, f"Expected exactly 1 warning notice, got {len(notices)}: {notices}"
    assert notices[0]["text"] == "Action aborted by user."
    assert notices[0]["level"] == "warning"

    # Status must end in Idle
    status_events = [e for e in events if e.get("type") == "status"]
    assert len(status_events) >= 1
    assert status_events[-1]["state"] == "Idle"

    # Must emit turn_complete
    turn_complete_events = [e for e in events if e.get("type") == "turn_complete"]
    assert len(turn_complete_events) == 1


@pytest.mark.asyncio
async def test_web_session_abort_idle_is_noop():
    """Verify that calling abort() when no task is active does not push spurious events."""
    session = WebSession(session_id="test_abort_idle")
    queue = session.bridge.subscribe()
    session.abort()

    assert queue.empty()
    session.bridge.unsubscribe(queue)


def test_websocket_abort_mid_turn(client):
    """Integration test: WebSocket client initiates a turn and then immediately aborts it."""
    session_id = "test_ws_abort"

    async def hanging_turn(*args, **kwargs):
        await asyncio.sleep(5)

    with (
        patch("src.web.session.checkpoint_mgr.create_checkpoint", return_value="dummy_sha"),
        patch("src.agents.agent_loop.ReActAgent.execute_turn", side_effect=hanging_turn),
        client.websocket_connect(f"/ws?session_id={session_id}") as ws,
    ):
        init_msg = ws.receive_json()
        assert init_msg["type"] == "session_init"

        # Client sends a prompt
        ws.send_json({"type": "user_message", "content": "analyze code"})

        # Wait for agent turn to transition to Working
        status_working = ws.receive_json()
        assert status_working.get("type") == "status"
        assert status_working.get("state") == "Working"

        # Client sends abort
        ws.send_json({"type": "abort"})

        # Receive subsequent events until turn_complete
        received_types = []
        notices = []
        for _ in range(10):
            msg = ws.receive_json()
            m_type = msg.get("type")
            received_types.append(m_type)
            if m_type == "notice":
                notices.append(msg)
            if m_type == "turn_complete":
                break

        assert "turn_complete" in received_types
        # Verify exactly one abort notice was received over WebSocket
        abort_notices = [n for n in notices if "aborted" in n.get("text", "").lower()]
        assert len(abort_notices) == 1
        assert abort_notices[0]["text"] == "Action aborted by user."
        ws.close()
