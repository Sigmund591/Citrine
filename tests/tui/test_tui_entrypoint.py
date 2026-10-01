# Citrine v0.5.0
# tests/tui/test_tui_entrypoint.py
# Purpose: Unit tests for TUI availability guards, degradation notices, lazy imports, and CLI entrypoint.

import importlib
import sys
from io import StringIO
from unittest.mock import patch

import pytest

import main as main_entrypoint
import src.tui.__main__ as tui_main
from src.tui import TUI_DISABLED_NOTICE


def test_tui_disabled_notice_content():
    """Verify that TUI_DISABLED_NOTICE follows the v0.6.0 roadmap degradation contract."""
    assert "[ERROR] Citrine TUI requires 'textual'" in TUI_DISABLED_NOTICE
    assert "pip install citrine[tui]" in TUI_DISABLED_NOTICE


def test_tui_main_exits_gracefully_when_dependencies_missing():
    """When textual is missing, python -m src.tui must print degradation notice and exit 1."""
    stderr_buf = StringIO()
    with patch("src.tui.__main__.is_tui_available", return_value=False), \
         patch("src.tui.app.run_tui") as mock_run_tui, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        tui_main.main()

    assert exc_info.value.code == 1
    assert TUI_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_run_tui.assert_not_called()


def test_tui_main_launches_app_when_dependencies_present():
    """When textual is present, python -m src.tui invokes run_tui."""
    with patch("src.tui.__main__.is_tui_available", return_value=True), \
         patch("src.tui.app.run_tui") as mock_run_tui:
        tui_main.main()
        mock_run_tui.assert_called_once()


def test_cli_default_subcommand_exits_gracefully_when_textual_missing():
    """When running `citrine` without arguments and textual is missing, exit cleanly with notice."""
    stderr_buf = StringIO()
    with patch("sys.argv", ["citrine"]), \
         patch("src.core.probes.is_tui_available", return_value=False), \
         patch("src.tui.app.run_tui") as mock_run_tui, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        main_entrypoint.main()

    assert exc_info.value.code == 1
    assert TUI_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_run_tui.assert_not_called()


def test_cli_tui_subcommand_exits_gracefully_when_textual_missing():
    """When running `citrine tui` without textual, exit cleanly with notice."""
    stderr_buf = StringIO()
    with patch("sys.argv", ["citrine", "tui"]), \
         patch("src.core.probes.is_tui_available", return_value=False), \
         patch("src.tui.app.run_tui") as mock_run_tui, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        main_entrypoint.main()

    assert exc_info.value.code == 1
    assert TUI_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_run_tui.assert_not_called()


def test_cli_default_launches_tui_when_dependencies_present():
    """When running `citrine` with textual installed, launch TUI."""
    with patch("sys.argv", ["citrine"]), \
         patch("src.core.probes.is_tui_available", return_value=True), \
         patch("src.tui.app.run_tui") as mock_run_tui:
        main_entrypoint.main()
        mock_run_tui.assert_called_once()


def test_cli_web_subcommand_does_not_require_textual():
    """When running `citrine web` in an environment without textual, launch web server without error."""
    with patch("sys.argv", ["citrine", "web"]), \
         patch("src.core.probes.is_tui_available", return_value=False), \
         patch("src.core.probes.is_web_available", return_value=True), \
         patch("src.web.server.main") as mock_web_main:
        main_entrypoint.main()
        mock_web_main.assert_called_once()


def test_cli_help_does_not_require_textual():
    """When running `citrine --help` in an environment without textual, print usage cleanly."""
    stdout_buf = StringIO()
    with patch("sys.argv", ["citrine", "--help"]), \
         patch("src.core.probes.is_tui_available", return_value=False), \
         patch("sys.stdout", stdout_buf):
        main_entrypoint.main()

    output = stdout_buf.getvalue()
    assert "Citrine:" in output
    assert "citrine tui" in output
    assert "citrine web" in output


def test_app_import_raises_import_error_when_textual_missing():
    """When textual is missing, importing src.tui.app raises ImportError with degradation notice."""
    with patch("src.tui.is_tui_available", return_value=False), \
         patch.dict("sys.modules"):
        sys.modules.pop("src.tui.app", None)
        with pytest.raises(ImportError) as exc_info:
            importlib.import_module("src.tui.app")
        assert TUI_DISABLED_NOTICE in str(exc_info.value)


def test_citrineos_backwards_compatible_import_from_main():
    """Verify that importing CitrineOS from main continues to return the class."""
    from main import CitrineOS as ImportedCitrineOS
    from src.tui.app import CitrineOS as CanonicalCitrineOS

    assert ImportedCitrineOS is CanonicalCitrineOS
