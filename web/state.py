# Citrine v0.3.0
# web/state.py
# Purpose: Shared in-memory active session registry for Web UI.

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from web.session import WebSession

__all__ = ["ACTIVE_SESSIONS", "get_active_session"]

ACTIVE_SESSIONS: dict[str, WebSession] = {}


def get_active_session(session_id: str | None = None) -> WebSession | None:
    """Return the targeted active session, or the most recent active session."""
    if session_id and session_id in ACTIVE_SESSIONS:
        return ACTIVE_SESSIONS[session_id]
    if ACTIVE_SESSIONS:
        return next(iter(ACTIVE_SESSIONS.values()))
    return None
