# Citrine
# src/tools/workspace_context.py
# Purpose: Workspace-confined execution context and path resolution sandbox.

from __future__ import annotations

import contextvars
import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.core.paths import get_session_dir as _core_get_session_dir

try:
    from src.intelligence import ASTManager
except ImportError:
    ASTManager = None  # type: ignore[assignment,misc]

# Module-level singleton: exactly one workspace context per process.
_executor: WorkspaceContext | None = None

_UNSET = object()
_active_session_id: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "active_session_id", default=_UNSET
)
_active_scribe: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "active_scribe", default=_UNSET
)


@contextmanager
def session_scope(session_id: str | None, scribe: Any = None) -> Generator[None, None, None]:
    """Context manager setting the active session_id and scribe for the current context.

    Automatically scopes session state to the calling async task and propagates
    to worker threads spawned via `asyncio.to_thread()`. This isolates concurrent
    sessions (e.g. multi-client Web UI or parallel tasks) from cross-talk when
    tools query `WorkspaceContext.get_session_dir()` or `WorkspaceContext.session_id`.
    """
    tok_sid = _active_session_id.set(session_id)
    tok_sc = _active_scribe.set(scribe)
    try:
        yield
    finally:
        _active_session_id.reset(tok_sid)
        _active_scribe.reset(tok_sc)


def get_executor() -> WorkspaceContext:
    """Get the current process-wide WorkspaceContext singleton."""
    if _executor is None:
        raise RuntimeError("WorkspaceContext not initialized")
    return _executor


get_workspace_context = get_executor


class WorkspaceContext:
    """Workspace-confined file-system context. Passed to tools as ``context``."""

    def __init__(self, workspace_root: str | Path, install_dir: str | Path):
        self.workspace_root = Path(workspace_root).resolve()
        self.install_dir = Path(install_dir).resolve()
        self._fallback_session_id: str | None = None
        # Bound alongside session_id via bind_session() — see get_session_dir().
        self._fallback_scribe: Any = None

        if ASTManager is not None:
            self.ast_manager: Any = ASTManager(self.workspace_root)
        else:
            self.ast_manager = None

        global _executor
        _executor = self

    @property
    def session_id(self) -> str | None:
        scoped = _active_session_id.get()
        if scoped is not _UNSET:
            return scoped
        return self._fallback_session_id

    @session_id.setter
    def session_id(self, value: str | None) -> None:
        self._fallback_session_id = value
        if _active_session_id.get() is not _UNSET:
            _active_session_id.set(value)

    @property
    def _scribe(self) -> Any:
        scoped = _active_scribe.get()
        if scoped is not _UNSET:
            return scoped
        return self._fallback_scribe

    @_scribe.setter
    def _scribe(self, value: Any) -> None:
        self._fallback_scribe = value
        if _active_scribe.get() is not _UNSET:
            _active_scribe.set(value)

    def bind_session(self, session_id: str, scribe: Any = None) -> None:
        """Single mutation point for fallback session_id (and the active MemoryScribe).

        All callers that need to (re)point this executor at a session —
        `main.py` (mount / home reset), `SessionController.load_session`,
        and `src/web/session.py` — go through this method instead of assigning
        `session_id`/`_scribe` directly, so `grep bind_session` is a
        complete inventory of who changes session state.

        `scribe`, when given, is what `get_session_dir()` defers to.
        `MemoryScribe` owns the canonical `.citrine/sessions/<id>` path — if
        that definition ever changes, every tool reading `get_session_dir()`
        follows automatically instead of independently reconstructing it.

        Per-turn output folder routing (tool_results_dir) is handled
        directly in agent_loop.execute_turn, which sets self.output_folder
        after bootstrap_turn returns the turn directory.
        """
        self.session_id = session_id
        self._scribe = scribe

    def get_session_dir(self) -> Path | None:
        """Canonical active-session directory: `.citrine/sessions/<session_id>`.

        Defers to the bound MemoryScribe's `session_dir` — the single source
        of truth for this path — so tools never reconstruct it themselves.
        Falls back to recomputing the same formula only when no scribe has
        been bound (e.g. a WorkspaceContext used standalone in tests).
        """
        scribe = self._scribe
        if scribe is not None:
            scribe_dir = getattr(scribe, "session_dir", None)
            if scribe_dir is not None:
                return Path(scribe_dir)
        sid = self.session_id
        if not sid:
            return None
        return _core_get_session_dir(self.workspace_root, sid)

    def get_path_hint(self, path: str) -> str:
        """Generate a hint when a path looks like it has a redundant prefix."""
        if "/" not in path or path.startswith("."):
            return ""
        first_segment = path.split("/", 1)[0]
        rest = path.split("/", 1)[1]
        try:
            first_resolved = (self.workspace_root / first_segment).resolve()
            if not first_resolved.exists():
                return f" Hint: paths are relative to the workspace root. Try '{rest}' instead of '{path}'."
        except Exception:
            pass
        return ""

    def resolve_file(self, rel_path: str) -> Path:
        """Resolve a path and ensure it is a file."""
        resolved = self._resolve_path(rel_path)
        if not resolved.is_file():
            hint = self.get_path_hint(rel_path)
            raise FileNotFoundError(f"[ERROR] File not found: {rel_path}.{hint}")
        return resolved

    def resolve_for_write(self, rel_path: str) -> Path:
        """Resolve a path and ensure it is safe for write/modification operations."""
        return self._resolve_path(rel_path, for_write=True)

    def _resolve_path(self, rel_path: str, for_write: bool = False) -> Path:
        if not rel_path:
            raise ValueError("Path argument must not be empty.")

        # 1. Strip bash-escaped spaces (common LLM hallucination)
        rel_path = rel_path.replace(r"\ ", " ")

        # 2. Fix stray spaces around directory separators (e.g. "Folder / File.md")
        rel_path = rel_path.replace(" / ", "/")

        was_in_workspace_abs = False
        try:
            p = Path(rel_path)
            # 3. If it's an absolute path inside the workspace, make it relative
            if p.is_absolute() and p.is_relative_to(self.workspace_root):
                rel_path = str(p.relative_to(self.workspace_root))
                was_in_workspace_abs = True
        except ValueError:
            pass

        # 4. Strip a redundant leading "{workspace_name}/" prefix only on reads/lookups
        # when no real "<workspace_name>" entry exists at the workspace root and the
        # stripped target actually exists on disk. Never strip on writes or when a
        # same-named package directory/file exists.
        workspace_name = self.workspace_root.name
        if (
            not for_write
            and not was_in_workspace_abs
            and workspace_name
            and rel_path.startswith(f"{workspace_name}/")
        ):
            stripped = rel_path[len(workspace_name) + 1 :]
            if (
                stripped
                and not os.path.lexists(self.workspace_root / workspace_name)
                and not os.path.lexists(self.workspace_root / rel_path)
                and os.path.lexists(self.workspace_root / stripped)
            ):
                rel_path = stripped

        resolved = (self.workspace_root / rel_path).resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise ValueError(
                f"Path traversal denied: '{rel_path}' resolves outside workspace root."
            )

        # Protect critical system files from agent tampering on write
        # If the installation directory is located inside the workspace (e.g. .venv/lib/citrine),
        # prevent the agent from modifying Citrine's own runtime files unless developing Citrine itself.
        if (
            for_write
            and self.install_dir != self.workspace_root
            and resolved.is_relative_to(self.install_dir)
        ):
            raise ValueError(
                "Access denied: Cannot modify Citrine installation files."
            )

        return resolved

