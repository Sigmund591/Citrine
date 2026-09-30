# Citrine v0.5.0
# tests/tui/test_bootstrap_controller.py
# Purpose: Unit tests for BootstrapController lifecycle startup and teardown.

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.paths import INSTALL_DIR
from src.tui.controllers.bootstrap_controller import (
    CITRINE_INSTALL_DIR,
    BootstrapController,
)


def test_bootstrap_controller_install_dir_ssot():
    """Verify CITRINE_INSTALL_DIR matches the canonical INSTALL_DIR from src.core.paths."""
    assert CITRINE_INSTALL_DIR == INSTALL_DIR


@pytest.mark.asyncio
async def test_bootstrap_controller_teardown_handles_shutdown():
    app = MagicMock()
    app.scribe = MagicMock()
    app.session_log = MagicMock()
    app.session_log.events = ["turn1"]
    app.tool_registry = MagicMock()
    app.tool_registry.shutdown = AsyncMock()
    app.workspace_mgr = MagicMock()

    controller = BootstrapController(app)
    await controller.teardown()

    app.scribe.consolidate.assert_called_once()
    app.tool_registry.shutdown.assert_awaited_once()
    app.workspace_mgr.update_master_index.assert_called_once()


@pytest.mark.asyncio
async def test_bootstrap_controller_teardown_when_attributes_none():
    app = MagicMock()
    app.tool_registry = None
    app.workspace_mgr = None

    controller = BootstrapController(app)
    # Must not raise when tool_registry and workspace_mgr are None
    await controller.teardown()


def test_bootstrap_controller_no_orphan_attributes():
    from main import CitrineOS
    app = CitrineOS.__new__(CitrineOS)
    app.__init__()
    controller = BootstrapController(app)
    assert not hasattr(controller, "_workspace_mgr")
    assert not hasattr(app, "turns_folder")
    assert not hasattr(app, "_stt_pulse_timer")
