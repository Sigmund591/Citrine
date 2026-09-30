# Citrine v0.5.0
# tests/core/test_paths.py
# Purpose: Unit tests for canonical path definitions in src/core/paths.py.

from pathlib import Path

from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT, get_workspace_root


def test_install_dir_points_to_repo_root():
    """INSTALL_DIR must point to the directory containing main.py and pyproject.toml."""
    assert (INSTALL_DIR / "main.py").exists()
    assert (INSTALL_DIR / "pyproject.toml").exists()


def test_workspace_root_defaults_to_cwd():
    """WORKSPACE_ROOT should default to current working directory when CITRINE_WORKSPACE_ROOT is not set."""
    assert WORKSPACE_ROOT == Path.cwd().resolve()


def test_get_workspace_root_respects_env_var(monkeypatch, tmp_path):
    """get_workspace_root() must honor CITRINE_WORKSPACE_ROOT when set."""
    monkeypatch.setenv("CITRINE_WORKSPACE_ROOT", str(tmp_path))
    assert get_workspace_root() == tmp_path.resolve()


def test_main_and_session_store_paths_ssot():
    """Verify main.py and session_store.py import canonical paths from src.core.paths."""
    import main
    from src.web import session_store

    assert main.CITRINE_INSTALL_DIR == INSTALL_DIR
    assert main.WORKSPACE_ROOT == WORKSPACE_ROOT
    assert session_store.CITRINE_INSTALL_DIR == INSTALL_DIR
    assert session_store.WORKSPACE_ROOT == WORKSPACE_ROOT
