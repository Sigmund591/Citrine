# Citrine v0.5.0
# tests/memory/test_paths.py
# Purpose: Regression tests for canonical memory/session path resolution.

from pathlib import Path
from unittest.mock import MagicMock

from src.core.paths import WORKSPACE_ROOT
from src.memory.paths import get_session_dir, get_working_memory_path


class FakeExecutor:
    def __init__(self, session_dir: Path | None):
        self._session_dir = session_dir

    def get_session_dir(self) -> Path | None:
        return self._session_dir


class FakeScribe:
    def __init__(
        self,
        session_dir: Path | str | None = None,
        workspace_root: Path | str | None = None,
        session_id: str | None = None,
    ):
        if session_dir is not None:
            self.session_dir = Path(session_dir)
        if workspace_root is not None:
            self.workspace_root = Path(workspace_root)
        if session_id is not None:
            self.session_id = session_id


def test_explicit_session_dir_takes_precedence(tmp_path: Path):
    """An explicit session_dir wins over the scribe-derived directory."""
    scribe_dir = tmp_path / "scribe_session"
    explicit_dir = tmp_path / "explicit_session"

    scribe = FakeScribe(session_dir=scribe_dir)
    result = get_working_memory_path(scribe, session_dir=explicit_dir)
    assert result == explicit_dir / "working_memory.md"


def test_scribe_session_dir_used_when_no_explicit_dir(tmp_path: Path):
    """A scribe with session_dir is used when no explicit dir is given."""
    scribe_dir = tmp_path / "scribe_session"
    scribe = FakeScribe(session_dir=scribe_dir)
    result = get_working_memory_path(scribe)
    assert result == scribe_dir / "working_memory.md"


def test_legacy_fallback_from_scribe_root_and_id(tmp_path: Path):
    """Older scribes without session_dir fall back to workspace_root/session_id."""
    scribe = FakeScribe(workspace_root=tmp_path, session_id="sess_123")
    result = get_working_memory_path(scribe)
    assert result == tmp_path / ".citrine" / "sessions" / "sess_123" / "working_memory.md"


def test_returns_none_when_no_context_available():
    """If nothing can resolve a session directory, return None."""
    assert get_working_memory_path() is None


def test_ensure_parent_creates_directory(tmp_path: Path):
    """ensure_parent=True creates the parent session directory if missing."""
    scribe = FakeScribe(session_dir=tmp_path / "new_session")
    path = get_working_memory_path(scribe, ensure_parent=True)
    assert path is not None
    assert path.parent.exists()


def test_scribe_session_dir_string_accepted(tmp_path: Path):
    """String session_dir values are normalized to Path."""
    scribe = MagicMock()
    scribe.session_dir = str(tmp_path / "session")
    result = get_working_memory_path(scribe)
    assert isinstance(result, Path)
    assert result == tmp_path / "session" / "working_memory.md"


def test_get_session_dir_default_and_explicit(tmp_path: Path):
    """get_session_dir uses WORKSPACE_ROOT by default or explicit root."""
    assert get_session_dir("sess_abc") == WORKSPACE_ROOT / ".citrine" / "sessions" / "sess_abc"
    assert get_session_dir("sess_abc", workspace_root=tmp_path) == tmp_path / ".citrine" / "sessions" / "sess_abc"


def test_legacy_fallback_defaults_to_workspace_root():
    """If scribe has session_id but workspace_root is None, fallback uses WORKSPACE_ROOT."""
    scribe = FakeScribe(workspace_root=None, session_id="sess_fallback")
    result = get_working_memory_path(scribe)
    assert result == WORKSPACE_ROOT / ".citrine" / "sessions" / "sess_fallback" / "working_memory.md"
