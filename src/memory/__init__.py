# Citrine v0.6.0
# src/memory/__init__.py
# Purpose: Memory domain package facade — persistence, session store, rollback engine, and SQLite index.

from src.memory.database import DatabaseManager
from src.memory.memory_scribe import MemoryScribe
from src.memory.paths import get_session_dir, get_working_memory_path
from src.memory.rollback import rollback_turn_state
from src.memory.session_store import (
    clear_session_title_cache,
    list_disk_sessions,
    load_presentation_snapshot,
    load_session_log,
    relative_time,
    save_presentation_snapshot,
)

__all__ = [
    "DatabaseManager",
    "MemoryScribe",
    "clear_session_title_cache",
    "get_session_dir",
    "get_working_memory_path",
    "list_disk_sessions",
    "load_presentation_snapshot",
    "load_session_log",
    "relative_time",
    "rollback_turn_state",
    "save_presentation_snapshot",
]
