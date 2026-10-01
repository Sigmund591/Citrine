# Citrine v0.5.0
# tests/web/test_web_entrypoint.py
# Purpose: Unit tests for web availability guards, degradation notices, and CLI entrypoint.

import importlib
import sys
from io import StringIO
from unittest.mock import patch

import pytest

import main as main_entrypoint
import src.web.__main__ as web_main
from src.web import WEB_DISABLED_NOTICE


def test_web_disabled_notice_content():
    """Verify that WEB_DISABLED_NOTICE follows the v0.6.0 roadmap degradation contract."""
    assert "[ERROR] Citrine Web UI requires" in WEB_DISABLED_NOTICE
    assert "pip install citrine[web]" in WEB_DISABLED_NOTICE


def test_web_main_exits_gracefully_when_dependencies_missing():
    """When web dependencies are missing, python -m src.web must print degradation notice and exit 1."""
    stderr_buf = StringIO()
    with patch("src.web.__main__.is_web_available", return_value=False), \
         patch("src.web.server.main") as mock_server_main, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        web_main.main()

    assert exc_info.value.code == 1
    assert WEB_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_server_main.assert_not_called()


def test_web_main_launches_server_when_dependencies_present():
    """When web dependencies are present, python -m src.web invokes server.main."""
    with patch("src.web.__main__.is_web_available", return_value=True), \
         patch("src.web.server.main") as mock_server_main:
        web_main.main()
        mock_server_main.assert_called_once()


def test_server_main_exits_gracefully_when_dependencies_missing():
    """When web dependencies are missing, running server.main directly exits with degradation notice."""
    from src.web import server

    stderr_buf = StringIO()
    with patch("src.web.server.is_web_available", return_value=False), \
         patch("uvicorn.run") as mock_uvicorn_run, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        server.main()

    assert exc_info.value.code == 1
    assert WEB_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_uvicorn_run.assert_not_called()


def test_server_import_raises_import_error_when_dependencies_missing():
    """When web dependencies are missing, importing src.web.server raises ImportError with degradation notice."""
    with patch("src.web.is_web_available", return_value=False), \
         patch.dict("sys.modules"):
        sys.modules.pop("src.web.server", None)
        with pytest.raises(ImportError) as exc_info:
            importlib.import_module("src.web.server")
        assert WEB_DISABLED_NOTICE in str(exc_info.value)


def test_cli_web_subcommand_exits_gracefully_when_dependencies_missing():
    """When running `citrine web` without optional web dependencies, exit cleanly with notice."""
    stderr_buf = StringIO()
    with patch("sys.argv", ["citrine", "web"]), \
         patch("src.core.probes.is_web_available", return_value=False), \
         patch("src.web.server.main") as mock_server_main, \
         patch("sys.stderr", stderr_buf), \
         pytest.raises(SystemExit) as exc_info:
        main_entrypoint.main()

    assert exc_info.value.code == 1
    assert WEB_DISABLED_NOTICE in stderr_buf.getvalue()
    mock_server_main.assert_not_called()


def test_cli_web_subcommand_launches_when_dependencies_present():
    """When running `citrine web` with optional web dependencies installed, launch server."""
    with patch("sys.argv", ["citrine", "web"]), \
         patch("src.core.probes.is_web_available", return_value=True), \
         patch("src.web.server.main") as mock_server_main:
        main_entrypoint.main()
        mock_server_main.assert_called_once()


def test_cli_help_flag_prints_usage():
    """When running `citrine --help`, display usage including web subcommand."""
    stdout_buf = StringIO()
    with patch("sys.argv", ["citrine", "--help"]), \
         patch("sys.stdout", stdout_buf):
        main_entrypoint.main()

    output = stdout_buf.getvalue()
    assert "Citrine:" in output
    assert "citrine web" in output
    assert "citrine --help" in output
