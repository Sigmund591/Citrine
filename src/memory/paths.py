# Citrine
# src/memory/paths.py
# Purpose: Single source of truth for memory and session artifact path resolution.
#          Sole resolver for `scratchpad.md` (`get_scratchpad_path()`) across MemoryScribe,
#          TUI, and Web, and session filesystem paths derived from MemoryScribe or explicit dirs.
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
    "get_scratchpad_path",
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


def get_scratchpad_path(
    scribe: MemoryScribe | Any | None = None,
    session_dir: Path | str | None = None,
    ensure_parent: bool = False,
) -> Path | None:
    """Return the canonical path to the session's scratchpad.md.

    Resolution order:
      1. Explicit ``session_dir`` if provided.
      2. ``scribe.session_dir`` if a scribe-like object is provided.

    Callers in higher layers (e.g. ``src.agents``) that need a fallback to the
    active tool executor's session directory should combine this helper with
    ``src.tools.workspace_context.get_executor()`` in their own layer.

    Args:
        scribe: A MemoryScribe instance or any object exposing ``session_dir``.
        session_dir: Optional explicit session directory. Takes precedence over
            the scribe-derived directory.
        ensure_parent: If True, create the parent directory if it does not exist.

    Returns:
        Path to ``scratchpad.md`` or None if no session context is available.
    """
    resolved: Path | None = None

    if session_dir is not None:
        resolved = Path(session_dir)
    elif scribe is not None:
        resolved = _scribe_session_dir(scribe)

    if resolved is None:
        return None

    path = resolved / "scratchpad.md"
    if ensure_parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path
