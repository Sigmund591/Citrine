# Citrine v0.5.0
# src/memory/paths.py
# Purpose: Canonical path resolution for memory/session artifacts.
# Owns: session filesystem paths derived from MemoryScribe or an explicit
#       session directory.
# Does NOT own: tool executor workspace paths (workspace_context.py) — those
#       live in the tools layer and must not be imported here.

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT
from src.core.paths import get_session_dir as _core_get_session_dir

if TYPE_CHECKING:
    from src.memory.memory_scribe import MemoryScribe

__all__ = [
    "INSTALL_DIR",
    "WORKSPACE_ROOT",
    "get_session_dir",
    "get_working_memory_path",
]


def get_session_dir(session_id: str, workspace_root: Path | str | None = None) -> Path:
    """Return the canonical session directory for a session ID under the workspace root."""
    root = Path(workspace_root) if workspace_root is not None else WORKSPACE_ROOT
    return _core_get_session_dir(root, session_id)


def _scribe_session_dir(scribe: Any) -> Path | None:
    """Return a MemoryScribe (or scribe-like object's) session_dir if valid."""
    session_dir = getattr(scribe, "session_dir", None)
    if isinstance(session_dir, (str, Path)):
        return Path(session_dir)
    return None


def _legacy_session_dir(scribe: Any) -> Path | None:
    """Fallback for older scribes without a session_dir attribute."""
    workspace_root = getattr(scribe, "workspace_root", None)
    session_id = getattr(scribe, "session_id", None)
    if isinstance(session_id, str):
        if isinstance(workspace_root, (str, Path)):
            return get_session_dir(session_id, workspace_root=workspace_root)
        return get_session_dir(session_id)
    return None


def get_working_memory_path(
    scribe: "MemoryScribe | Any | None" = None,
    session_dir: Path | str | None = None,
    ensure_parent: bool = False,
) -> Path | None:
    """Return the canonical path to the session's working_memory.md.

    Resolution order:
      1. Explicit ``session_dir`` if provided.
      2. ``scribe.session_dir`` if a scribe-like object is provided.
      3. Legacy fallback from ``scribe.workspace_root`` + ``scribe.session_id``.

    Callers in higher layers (e.g. ``src.agents``) that need a fallback to the
    active tool executor's session directory should combine this helper with
    ``src.tools.workspace_context.get_executor()`` in their own layer.

    Args:
        scribe: A MemoryScribe instance or any object exposing ``session_dir``,
            ``workspace_root``, and/or ``session_id``.
        session_dir: Optional explicit session directory. Takes precedence over
            the scribe-derived directory.
        ensure_parent: If True, create the parent directory if it does not exist.

    Returns:
        Path to ``working_memory.md`` or None if no session context is available.
    """
    resolved: Path | None = None

    if session_dir is not None:
        resolved = Path(session_dir)
    elif scribe is not None:
        resolved = _scribe_session_dir(scribe)
        if resolved is None:
            resolved = _legacy_session_dir(scribe)

    if resolved is None:
        return None

    path = resolved / "working_memory.md"
    if ensure_parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path
