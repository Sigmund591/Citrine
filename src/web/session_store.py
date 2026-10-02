# Citrine v0.5.0
# src/web/session_store.py
# Purpose: Single source of truth for all session disk persistence.
#          Moved from src/web/session.py to eliminate duplicated rollback logic
#          and scattered disk queries.
#

from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.agents.session_log import SessionLog
from src.core.paths import (
    INSTALL_DIR,
    WORKSPACE_ROOT,
    get_sessions_dir,
)
from src.memory.rollback import rollback_turn_state

if TYPE_CHECKING:
    from src.web.session import WebSession

logger = logging.getLogger("citrine.web.session_store")

# Resolved once at import time — sourced from canonical src.core.paths.
CITRINE_INSTALL_DIR = INSTALL_DIR
WORKSPACE_ROOT = WORKSPACE_ROOT

import os

from src.memory.session_store import (
    _SESSION_TITLE_CACHE,
    SessionMetadata,
    _history_digest,
    _presentation_path,
    _relative_time,
    clear_session_title_cache,
    list_disk_sessions,
    load_presentation_snapshot,
    load_session_log,
    save_presentation_snapshot,
)

__all__ = [
    "CITRINE_INSTALL_DIR",
    "SessionMetadata",
    "WORKSPACE_ROOT",
    "_SESSION_TITLE_CACHE",
    "_history_digest",
    "_presentation_path",
    "_relative_time",
    "clear_session_title_cache",
    "list_disk_sessions",
    "list_sessions",
    "load_presentation_snapshot",
    "load_session_history",
    "load_session_log",
    "os",
    "rollback_turn_state",
    "save_presentation_snapshot",
]

# ── Disk-level session queries ─────────────────────────────────────────────────


def list_sessions(workspace_root: Path) -> list[SessionMetadata]:
    """List all available sessions with metadata, sorted newest first."""
    from src.web.state import ACTIVE_SESSIONS

    disk_sessions = list_disk_sessions(workspace_root)
    sessions_dir = get_sessions_dir(workspace_root).resolve()

    seen_ids: set[str] = set()
    result: list[SessionMetadata] = []

    # First, collect any active sessions in memory that have user prompt events and belong to this workspace
    for s_id, active in list(ACTIVE_SESSIONS.items()):
        active_dir = getattr(active, "session_dir", None)
        if active_dir is not None:
            try:
                if not Path(active_dir).resolve().is_relative_to(sessions_dir):
                    continue
            except (ValueError, AttributeError):
                continue
        elif not sessions_dir.exists():
            continue

        if active.session_log and active.session_log.events:
            has_user_prompt = any(
                ev.kind == "user" and ev.content and not ev.content.strip().startswith("<system_notice>")
                for ev in active.session_log.events
            )
            if has_user_prompt:
                seen_ids.add(s_id)
                if s_id not in _SESSION_TITLE_CACHE or _SESSION_TITLE_CACHE[s_id] == s_id:
                    for ev in active.session_log.events:
                        if ev.kind == "user" and ev.content and not ev.content.strip().startswith("<system_notice>"):
                            prompt_text = " ".join(ev.content.strip().split())
                            if prompt_text and prompt_text.lower() != "chat":
                                _SESSION_TITLE_CACHE[s_id] = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
                                break
                title = _SESSION_TITLE_CACHE.get(s_id, s_id)
                created_at = s_id
                try:
                    dt = datetime.strptime(s_id, "%Y%m%d_%H%M%S")
                    created_at = dt.isoformat()
                except ValueError:
                    pass
                is_busy = bool(active._active_task and not active._active_task.done())
                result.append(
                    SessionMetadata(
                        id=s_id,
                        title=title,
                        relative_time=_relative_time(s_id),
                        turn_count=max(1, active.turn_count),
                        created_at=created_at,
                        is_busy=is_busy,
                    )
                )

    for s_info in disk_sessions:
        s_id = s_info["id"]
        if s_id in seen_ids:
            continue
        seen_ids.add(s_id)
        active = ACTIVE_SESSIONS.get(s_id)
        is_busy = bool(active and active._active_task and not active._active_task.done())
        s_info["is_busy"] = is_busy
        result.append(s_info)

    result.sort(key=lambda x: x["id"], reverse=True)
    return result


def load_session_history(workspace_root: Path, session_id: str) -> list[dict]:
    """Load and reconstruct turns for a session from memory or disk.

    Returns a list of reconstructed turn view-models (same as WebSession uses).
    """
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = get_sessions_dir(workspace_root).resolve()
    from src.web.state import ACTIVE_SESSIONS
    active = ACTIVE_SESSIONS.get(session_id)
    if active and active.session_log is not None:
        active_dir = getattr(active, "session_dir", None)
        belongs_to_ws = True
        if active_dir is not None:
            try:
                belongs_to_ws = Path(active_dir).resolve().is_relative_to(sessions_dir)
            except (ValueError, AttributeError):
                belongs_to_ws = False
        if belongs_to_ws:
            from src.web.reconstruction import reconstruct_turns_from_events
            if active.bridge._seeded or active.bridge._seq:
                return active.bridge.snapshot()["turns"]
            return reconstruct_turns_from_events(active.session_log.events)

    session_log = load_session_log(workspace_root, session_id) or SessionLog()
    snapshot = load_presentation_snapshot(workspace_root, session_id, session_log)
    if snapshot is not None:
        return snapshot["turns"]

    from src.web.reconstruction import reconstruct_turns_from_events

    return reconstruct_turns_from_events(session_log.events)


def delete_session(workspace_root: Path, session_id: str) -> bool:
    """Safely delete a session directory from disk."""
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = get_sessions_dir(workspace_root).resolve()
    target_dir = (sessions_dir / session_id).resolve()

    if not target_dir.is_relative_to(sessions_dir):
        raise ValueError("Path traversal attempt detected")

    if not target_dir.exists():
        return False

    shutil.rmtree(target_dir)
    _SESSION_TITLE_CACHE.pop(session_id, None)
    return True


# ── Unified rollback ──────────────────────────────────────────────────────────


def rollback_session(
    workspace_root: Path,
    session_id: str,
    target_turn: int,
    active_session: WebSession | None = None,
) -> dict[str, Any]:
    """Rollback a session to a specific turn number.

    Handles both online sessions (active WebSocket connection) and offline
    sessions (no active connection). Delegates canonical workspace, directory,
    and history rollback to src.memory.rollback.rollback_turn_state, then
    reconstructs presentation turn view-models and updates snapshots.

    Returns a standardised result dict with keys:
      success, target_turn, turns, reverted_files
    """
    # Capture the matching view before canonical rollback invalidates its hash.
    prior_log = active_session.session_log if active_session else load_session_log(workspace_root, session_id)
    prior_snapshot = (load_presentation_snapshot(workspace_root, session_id, prior_log)
                      if prior_log is not None else None)

    session_log = active_session.session_log if active_session else prior_log
    scribe = active_session.scribe if active_session else None

    # Delegate canonical rollback
    res = rollback_turn_state(
        workspace_root=workspace_root,
        session_id=session_id,
        target_turn=target_turn,
        session_log=session_log,
        scribe=scribe,
    )

    if active_session is not None:
        active_session.turn_count = max(1, target_turn - 1)
        new_turns = _reconstruct_turns(active_session.session_log)
    else:
        new_turns = _reconstruct_turns(session_log) if session_log else []
        if prior_snapshot is not None:
            prior_snapshot["turns"] = [t for t in prior_snapshot["turns"] if t["turnNumber"] < target_turn]
            prior_snapshot["seq"] += 1
            prior_snapshot["status"]["state"] = "Idle"
            save_presentation_snapshot(workspace_root, session_id, session_log or SessionLog(), prior_snapshot)
            new_turns = prior_snapshot["turns"]

    return {
        "success": True,
        "target_turn": target_turn,
        "turns": new_turns,
        "reverted_files": res["reverted_files"],
    }


def _reconstruct_turns(session_log: SessionLog) -> list[dict]:
    """Reconstruct turn view-models from a SessionLog (avoids circular import)."""
    try:
        from src.web.reconstruction import reconstruct_turns_from_events

        return reconstruct_turns_from_events(session_log.events)
    except Exception:
        return []
