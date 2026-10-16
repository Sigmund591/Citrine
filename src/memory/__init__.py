# Citrine
# src/memory/__init__.py
# Purpose: Memory domain package facade — persistence, session store, rollback engine, and SQLite index.

from src.memory.database import (
    DatabaseManager,
    SessionSearchResult,
    TurnSearchResult,
    sanitize_fts5_query,
)
from src.memory.memory_scribe import MemoryScribe, clear_scratchpad
from src.memory.paths import get_scratchpad_path, get_session_dir
from src.memory.rollback import resolve_undo_target, rollback_turn_state
from src.memory.session_store import (
    PersistedEvent,
    PersistedSessionHistory,
    SessionMetadata,
    clear_session_title_cache,
    format_session_title,
    generate_session_id,
    list_disk_sessions,
    load_persisted_session,
    load_presentation_snapshot,
    load_session_log,
    migrate_persisted_events,
    relative_time,
    save_persisted_session,
    save_presentation_snapshot,
    set_session_title,
)

__all__ = [
    "DatabaseManager",
    "MemoryScribe",
    "PersistedEvent",
    "PersistedSessionHistory",
    "SessionMetadata",
    "SessionSearchResult",
    "TurnSearchResult",
    "clear_scratchpad",
    "clear_session_title_cache",
    "format_session_title",
    "generate_session_id",
    "get_scratchpad_path",
    "get_session_dir",
    "list_disk_sessions",
    "load_persisted_session",
    "load_presentation_snapshot",
    "load_session_log",
    "migrate_persisted_events",
    "relative_time",
    "resolve_undo_target",
    "rollback_turn_state",
    "sanitize_fts5_query",
    "save_persisted_session",
    "save_presentation_snapshot",
    "set_session_title",
]

