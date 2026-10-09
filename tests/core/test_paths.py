# Citrine
# tests/core/test_paths.py
# Purpose: Unit tests for canonical path definitions in src/core/paths.py.

from pathlib import Path

import pytest

from src.core.paths import (
    CITRINE_SUBDIR,
    INSTALL_DIR,
    WORKSPACE_ROOT,
    get_citrine_dir,
    get_db_path,
    get_logs_dir,
    get_memory_dir,
    get_murmurs_path,
    get_prompts_dir,
    get_pronunciations_path,
    get_session_dir,
    get_sessions_dir,
    get_turns_dir,
    get_workspace_manifest_path,
    get_workspace_root,
)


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


# ---------------------------------------------------------------------------
# Subpath helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def root(tmp_path):
    return tmp_path


def test_citrine_subdir_constant():
    """CITRINE_SUBDIR must be the string '.citrine'."""
    assert CITRINE_SUBDIR == ".citrine"


def test_get_citrine_dir(root):
    assert get_citrine_dir(root) == root / ".citrine"


def test_get_sessions_dir(root):
    assert get_sessions_dir(root) == root / ".citrine" / "sessions"


def test_get_session_dir(root):
    sid = "abc123"
    assert get_session_dir(root, sid) == root / ".citrine" / "sessions" / sid


def test_get_logs_dir(root):
    assert get_logs_dir(root) == root / ".citrine" / "logs"


def test_get_memory_dir(root):
    assert get_memory_dir(root) == root / ".citrine" / "memory"


def test_get_prompts_dir(root):
    assert get_prompts_dir(root) == root / ".citrine" / "prompts"


def test_get_workspace_manifest_path(root):
    assert get_workspace_manifest_path(root) == root / ".citrine" / "workspace.yaml"


def test_get_murmurs_path(root):
    assert get_murmurs_path(root) == root / ".citrine" / "murmurs.yaml"


def test_get_pronunciations_path(root):
    assert get_pronunciations_path(root) == root / ".citrine" / "pronunciations.yaml"


def test_get_turns_dir(root):
    session_dir = get_session_dir(root, "session_123")
    assert get_turns_dir(session_dir) == session_dir / "turns"


def test_get_db_path(root):
    assert get_db_path(root) == root / ".citrine" / "memory" / "citrine_memory.db"


def test_helpers_accept_both_install_and_workspace_roots():
    """Helpers must work identically with INSTALL_DIR and WORKSPACE_ROOT to confirm
    they are truly root-agnostic."""
    assert get_memory_dir(INSTALL_DIR).parent.name == ".citrine"
    assert get_sessions_dir(WORKSPACE_ROOT).parent.name == ".citrine"
    assert get_session_dir(INSTALL_DIR, "x").parent == get_sessions_dir(INSTALL_DIR)
    assert get_db_path(WORKSPACE_ROOT) == WORKSPACE_ROOT / ".citrine" / "memory" / "citrine_memory.db"
