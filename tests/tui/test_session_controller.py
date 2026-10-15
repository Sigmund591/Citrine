# Citrine
# tests/tui/test_session_controller.py
# Purpose: Unit tests for SessionController session creation and loading.

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tui.controllers.session_controller import SessionController


@pytest.mark.asyncio
async def test_session_controller_create_new_session(tmp_path):
    app = MagicMock()
    app.workspace_context = MagicMock()
    app.workspace_context.workspace_root = tmp_path
    app.agent = MagicMock()

    controller = SessionController(app)

    with patch("src.memory.memory_scribe.MemoryScribe.initialize", new_callable=AsyncMock):
        session_id = await controller.create_new_session()

    assert session_id is not None
    assert app.session_id == session_id
    assert app.scribe is not None
    app.workspace_context.bind_session.assert_called_once_with(session_id, app.scribe)
    assert app.agent.scribe == app.scribe


@pytest.mark.asyncio
async def test_session_controller_load_session_syncs_turn_count(tmp_path):
    app = MagicMock()
    app.workspace_context = MagicMock()
    app.workspace_context.workspace_root = tmp_path
    app.agent = MagicMock()
    app._timeline = MagicMock()
    app._timeline.mount = AsyncMock()

    # Create dummy session structure with chat history
    turns_dir = tmp_path / ".citrine" / "sessions" / "test_session_01" / "turns"
    turn_1_dir = turns_dir / "turn_1"
    turn_1_dir.mkdir(parents=True)
    ch_file = turn_1_dir / "chat_history.json"
    ch_file.write_text('{"schema_version": 2, "events": [{"kind": "user", "turn": 1, "content": "hi", "timestamp": "12:00:00"}]}', encoding="utf-8")

    controller = SessionController(app)

    with patch("src.memory.memory_scribe.MemoryScribe.initialize", new_callable=AsyncMock):
        await controller.load_session("test_session_01")

    # turn_count holds the last persisted turn; the submit path increments it
    # when the log has events, so the next prompt lands on turn 2.
    assert app.turn_count == 1
    app._sync_turn_count.assert_called_once()
    app.update_status.assert_called_with("Idle")


@pytest.mark.asyncio
async def test_session_controller_resume_next_prompt_is_consecutive_turn(tmp_path):
    """Resuming a 3-turn session must put the next prompt on turn 4, not 5.

    Mirrors the TUI submit rule (`if session_log.events: _increment_turn()`)
    and matches WebSession resume, which sets turn_count to the last turn.
    """
    app = MagicMock()
    app.workspace_context = MagicMock()
    app.workspace_context.workspace_root = tmp_path
    app.agent = MagicMock()
    app._timeline = MagicMock()
    app._timeline.mount = AsyncMock()

    turn_dir = tmp_path / ".citrine" / "sessions" / "resume_3turns" / "turns" / "turn_3"
    turn_dir.mkdir(parents=True)
    events = ",".join(
        f'{{"kind": "user", "turn": {n}, "content": "q{n}", "timestamp": "12:00:0{n}"}}'
        for n in (1, 2, 3)
    )
    (turn_dir / "chat_history.json").write_text(
        f'{{"schema_version": 2, "events": [{events}]}}', encoding="utf-8"
    )

    controller = SessionController(app)
    with patch("src.memory.memory_scribe.MemoryScribe.initialize", new_callable=AsyncMock):
        await controller.load_session("resume_3turns")

    assert app.turn_count == 3
