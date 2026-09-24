# Citrine v0.3.0
# tests/conftest.py
# Purpose: Shared pytest configuration and cleanup fixtures.

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SESSIONS_DIR = ROOT / ".citrine" / "sessions"


def _list_test_session_dirs() -> set[Path]:
    """Return existing test-created session directories under `.citrine/sessions`."""
    if not SESSIONS_DIR.exists():
        return set()
    return {p for p in SESSIONS_DIR.iterdir() if p.is_dir() and p.name.startswith("test_")}


@pytest.fixture(autouse=True, scope="session")
def cleanup_test_sessions():
    """Remove session directories created by tests from the real workspace.

    Several web and integration tests instantiate ``WebSession`` or
    ``MemoryScribe`` against ``Path.cwd()`` (the repository root). Those runs
    leave behind ``.citrine/sessions/test_*`` directories. This fixture deletes
    any such directories that appear during the test session.
    """
    before = _list_test_session_dirs()
    yield
    for path in _list_test_session_dirs() - before:
        shutil.rmtree(path, ignore_errors=True)
