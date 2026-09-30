# Citrine v0.5.0
# src/memory/database.py
# Purpose: Manages the SQLite database for persistent memory — FTS5 full-text
#          search over turns and artifacts.
#

import asyncio
import contextlib
import logging
from pathlib import Path

import aiosqlite

from src.core.paths import get_memory_dir

logger = logging.getLogger(__name__)


class DatabaseManager:
    def __init__(self, workspace_root: Path):
        self.db_dir = get_memory_dir(workspace_root)
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.db_dir / "citrine_memory.db"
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

