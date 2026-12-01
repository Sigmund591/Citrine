# Citrine
# src/memory/database.py
# Purpose: Single source of truth for SQLite persistent memory and FTS5 turn indexing.
#          `DatabaseManager.search_turns()`, `purge_fts_entries()`, and `sanitize_fts5_query()`
#          are the sole authorities for FTS5 full-text indexing, rolled-back/deleted row
#          cleanup, query token sanitization, and structured turn search returns
#          (`SessionSearchResult`, `TurnSearchResult`) across agent tools and memory systems.
#

import asyncio
import contextlib
import logging
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from src.core.paths import get_db_path

logger = logging.getLogger(__name__)

__all__ = [
    "DatabaseManager",
    "SessionSearchResult",
    "TurnSearchResult",
    "purge_fts_entries",
    "sanitize_fts5_query",
]


@dataclass(frozen=True, slots=True)
class TurnSearchResult:
    """Structured search result for a turn matching an FTS5 query."""

    session_id: str
    turn_id: str
    timestamp: str
    snippet: str


@dataclass(frozen=True, slots=True)
class SessionSearchResult:
    """Container for FTS5 turn search results and index status."""

    index_built: bool
    results: list[TurnSearchResult]


def sanitize_fts5_query(query: str) -> str:
    """Sanitize arbitrary search queries for safe SQLite FTS5 MATCH evaluation.

    Extracts terms or quoted phrases and wraps them as escaped FTS5 string literals
    to prevent syntax errors or column lookup failures caused by colons, brackets,
    boolean keywords (AND, OR, NOT), or unmatched quotes.
    """
    if not query:
        return ""

    # Strip null bytes and ASCII control characters that break SQLite FTS5
    query = re.sub(r"[\x00-\x1f\x7f]", " ", query)

    tokens = re.findall(r'"[^"]*"|\S+', query)
    safe_tokens: list[str] = []
    for tok in tokens:
        if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            clean = tok[1:-1].replace('"', '""')
        else:
            clean = tok.replace('"', '""')
        clean = clean.strip()
        if clean:
            safe_tokens.append(f'"{clean}"')

    return " ".join(safe_tokens)


def purge_fts_entries(
    workspace_root: Path,
    *,
    session_id: str,
    turn_ids: set[str] | None = None,
    path_prefixes: list[str] | None = None,
    purge_all_session_turns: bool = False,
) -> None:
    """Synchronously delete rolled-back or deleted FTS5 rows from citrine_memory.db.

    Runs only when the database file already exists so rollback/delete calls never
    create an empty database as a side effect.
    """
    db_path = get_db_path(workspace_root)
    if not db_path.exists():
        return

    try:
        with contextlib.closing(sqlite3.connect(db_path, timeout=20.0)) as conn:
            has_turns = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='turns_fts'"
            ).fetchone()
            if has_turns:
                cols = {
                    row[1]
                    for row in conn.execute("PRAGMA table_info(turns_fts)").fetchall()
                    if len(row) > 1
                }
                if purge_all_session_turns and "session_id" in cols:
                    conn.execute(
                        "DELETE FROM turns_fts WHERE session_id = ?",
                        (session_id,),
                    )
                if turn_ids:
                    for tid in turn_ids:
                        if "session_id" in cols:
                            conn.execute(
                                "DELETE FROM turns_fts WHERE session_id = ? AND turn_id = ?",
                                (session_id, tid),
                            )
                            conn.execute(
                                "DELETE FROM turns_fts WHERE (session_id IS NULL OR session_id = '') AND turn_id = ?",
                                (tid,),
                            )
                        else:
                            conn.execute(
                                "DELETE FROM turns_fts WHERE turn_id = ?",
                                (tid,),
                            )

            if path_prefixes:
                has_artifacts = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='artifacts_fts'"
                ).fetchone()
                if has_artifacts:
                    for prefix in path_prefixes:
                        conn.execute(
                            "DELETE FROM artifacts_fts WHERE path LIKE ?",
                            (f"{prefix}%",),
                        )

            conn.commit()
    except sqlite3.Error as e:
        logger.warning("Failed to purge FTS entries for session %s: %s", session_id, e)


class DatabaseManager:
    def __init__(self, workspace_root: Path):
        self.db_path = get_db_path(workspace_root)
        self.db_dir = self.db_path.parent
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self._schema_initialized = False

    @contextlib.asynccontextmanager
    async def session(self):
        """Provides a thread-safe, isolated async connection context."""
        conn = await aiosqlite.connect(self.db_path, timeout=20.0)
        conn.row_factory = aiosqlite.Row

        # Pragmas for performance, concurrency, and integrity
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")

        if not self._schema_initialized:
            await self._init_schema(conn)
            self._schema_initialized = True

        try:
            yield conn
        finally:
            await conn.close()

    # ── Main schema entry-point ─────────────────────────────────────────

    async def _init_schema(self, conn: aiosqlite.Connection):
        # Turns and Artifacts FTS tables for MemoryScribe
        await conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                session_id, turn_id, timestamp, user_goal, chat_history
            );
        """)
        # Ensure session_id column exists on pre-existing turns_fts tables
        cursor = await conn.execute("PRAGMA table_info(turns_fts);")
        if hasattr(cursor, "fetchall"):
            res = cursor.fetchall()
            rows = await res if asyncio.iscoroutine(res) else (res or [])
            cols = [r[1] for r in rows if len(r) > 1]
            if cols and "session_id" not in cols:
                await conn.execute("""
                    CREATE VIRTUAL TABLE turns_fts_v2 USING fts5(
                        session_id, turn_id, timestamp, user_goal, chat_history
                    );
                """)
                await conn.execute("""
                    INSERT INTO turns_fts_v2 (turn_id, timestamp, user_goal, chat_history)
                    SELECT turn_id, timestamp, user_goal, chat_history FROM turns_fts;
                """)
                await conn.execute("DROP TABLE turns_fts;")
                await conn.execute("ALTER TABLE turns_fts_v2 RENAME TO turns_fts;")

        await conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS artifacts_fts USING fts5(
                path, category, content
            );
        """)
        await conn.commit()

    async def search_turns(self, query: str, limit: int = 5) -> SessionSearchResult:
        """Search past turns in turns_fts using sanitized query tokens.

        Returns:
            SessionSearchResult with index_built=True/False and a list of TurnSearchResult.
        """
        safe_query = sanitize_fts5_query(query)
        if not safe_query:
            return SessionSearchResult(index_built=True, results=[])

        try:
            async with self.session() as conn:
                count_cursor = await conn.execute("SELECT 1 FROM turns_fts LIMIT 1;")
                has_rows = await count_cursor.fetchone()
                if not has_rows:
                    return SessionSearchResult(index_built=False, results=[])

                cursor = await conn.execute(
                    """
                    SELECT session_id, turn_id, timestamp,
                           snippet(turns_fts, -1, '[', ']', '...', 64) as snippet
                    FROM turns_fts
                    WHERE turns_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?;
                    """,
                    (safe_query, limit),
                )
                rows = await cursor.fetchall()
                results = []
                for row in rows:
                    try:
                        raw_sid = row["session_id"]
                        sess_id_str = str(raw_sid) if raw_sid else ""
                    except (IndexError, KeyError):
                        sess_id_str = ""
                    results.append(
                        TurnSearchResult(
                            session_id=sess_id_str,
                            turn_id=str(row["turn_id"] or "Unknown"),
                            timestamp=str(row["timestamp"] or "Unknown"),
                            snippet=str(row["snippet"] or "").strip(),
                        )
                    )

                return SessionSearchResult(index_built=True, results=results)
        except (aiosqlite.OperationalError, Exception) as e:
            if "no such table" in str(e).lower():
                return SessionSearchResult(index_built=False, results=[])
            raise
