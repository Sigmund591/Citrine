# Citrine v0.5.0
# tests/conftest.py
# Purpose: Shared pytest configuration and cleanup fixtures.

from __future__ import annotations

import contextlib
import shutil
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
SESSIONS_DIR = ROOT / ".citrine" / "sessions"

# Patch Starlette TestClient.websocket_connect to gracefully close sockets before ExitStack teardown.
# Without this, TestClient.__exit__ dispatches close(1000) and cs.cancel() back-to-back,
# racing AnyIO CancelScope cancellation against the ASGI handler cleanup.
_orig_websocket_connect = TestClient.websocket_connect


@contextmanager
def _safe_websocket_connect(
    self: TestClient, *args: Any, **kwargs: Any
) -> Generator[Any, None, None]:
    with _orig_websocket_connect(self, *args, **kwargs) as ws:
        try:
            yield ws
        finally:
            with contextlib.suppress(Exception):
                ws.close()
                time.sleep(0.005)


TestClient.websocket_connect = _safe_websocket_connect  # type: ignore[assignment]


def _list_test_session_dirs() -> set[Path]:
    """Return existing test-created session directories under `.citrine/sessions`."""
    if not SESSIONS_DIR.exists():
        return set()
    return {p for p in SESSIONS_DIR.iterdir() if p.is_dir() and p.name.startswith("test_")}


@pytest.fixture(autouse=True)
def restore_global_registry():
    """Snapshot and restore the global ToolRegistry's mutable capability state.

    The registry is a process-wide singleton. Tests that disable or unlock tools
    on it must not leak that state into later tests (order-dependent failures).
    """
    from src.tools.registry import registry

    saved = (
        set(registry.unlocked_tools),
        set(registry._base_unlocked),
        set(registry.disabled_tools),
        set(registry.disabled_skills),
        list(registry._unlock_events),
    )
    yield
    registry.unlocked_tools = saved[0]
    registry._base_unlocked = saved[1]
    registry.disabled_tools = saved[2]
    registry.disabled_skills = saved[3]
    registry._unlock_events = saved[4]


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
