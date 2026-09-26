# Citrine v0.3.0
# tests/ui/test_session_controller.py
# Purpose: Unit tests for SessionController session creation and loading.

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.ui.controllers.session_controller import SessionController


@pytest.mark.asyncio
async def test_session_controller_create_new_session(tmp_path):
    app = MagicMock()
    app.tool_executor = MagicMock()
    app.tool_executor.workspace_root = tmp_path
    app.agent = MagicMock()

    controller = SessionController(app)

    with patch("src.memory.memory_scribe.MemoryScribe.initialize", new_callable=AsyncMock):
        session_id = await controller.create_new_session()

    assert session_id is not None
    assert app.session_id == session_id
    assert app.scribe is not None
    app.tool_executor.bind_session.assert_called_once_with(session_id, app.scribe)
    assert app.agent.scribe == app.scribe
