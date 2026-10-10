# Citrine
# src/web/state.py
# Purpose: Single source of truth for live web connections (`ACTIVE_SESSIONS`)
#          and workspace indexing state (`WORKSPACE_INDEXED`).

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.web.session import WebSession

__all__ = ["ACTIVE_SESSIONS", "get_active_session"]

ACTIVE_SESSIONS: dict[str, WebSession] = {}
# Process-lifetime tombstones prevent stale tabs from recreating deleted sessions.
DELETED_SESSION_IDS: set[str] = set()
DELETION_TASKS: dict[str, asyncio.Task] = {}
SERVER_CLOSING: bool = False
WORKSPACE_INDEXED: bool = False


def session_unavailable(session_id: str) -> bool:
    session = ACTIVE_SESSIONS.get(session_id)
    return SERVER_CLOSING or session_id in DELETED_SESSION_IDS or bool(session and session.is_closing)


def discard_idle_session(session: WebSession) -> None:
    """Never remove DELETE's closing reservation or another session's entry."""
    if (
        not session.is_closing
        and not session.is_busy
        and not session.bridge._subscribers
        and ACTIVE_SESSIONS.get(session.session_id) is session
    ):
        ACTIVE_SESSIONS.pop(session.session_id)


def get_active_session(session_id: str | None = None) -> WebSession | None:
    """Return the targeted active session, or the most recent active session."""
    if session_id and session_id in ACTIVE_SESSIONS:
        return ACTIVE_SESSIONS[session_id]
    if ACTIVE_SESSIONS:
        return next(iter(ACTIVE_SESSIONS.values()))
    return None
