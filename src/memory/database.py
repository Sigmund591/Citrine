# Citrine v0.2.0
# src/memory/database.py
# Version: 1
# Purpose: Manages SQLite database for persistent memory and file indexing, including FTS5 for search and vector storage.
#
# Owns:
#   - SQLite connection lifecycle and aiosqlite pools.
#   - Table schemas (FTS5, vector tables).
#   - Raw SQL execution and transaction blocks.
#
# Does NOT own:
#   - Business logic for which files get indexed.
#   - Embedding generation (semantic_search.py).
#   - The actual memory markdown layouts (memory_scribe.py).

import aiosqlite
import sqlite_vec
import struct
from pathlib import Path
from typing import List, Optional
import contextlib
import logging

logger = logging.getLogger(__name__)


class DatabaseManager:
    def __init__(self, workspace_root: Path):
        self.db_dir = workspace_root / ".citrine" / "memory"
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.db_dir / "citrine_memory.db"
        self._schema_initialized = False

    @contextlib.asynccontextmanager
    async def session(self):
        """Provides a thread-safe, isolated async connection context."""
        conn = await aiosqlite.connect(self.db_path, timeout=20.0)
        conn.row_factory = aiosqlite.Row

        # Load sqlite-vec extension
        await conn.enable_load_extension(True)
        try:
            await conn.execute(
                f"SELECT load_extension('{sqlite_vec.loadable_path()}')"
            )
        except Exception as e:
            logger.error(f"Failed to load sqlite-vec: {e}")
        await conn.enable_load_extension(False)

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

    async def _init_schema(self, conn: aiosqlite.Connection):
        # Table: indexed_files
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS indexed_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT UNIQUE NOT NULL,
                mtime REAL NOT NULL
            );
        """)

        # Table: semantic_chunks
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS semantic_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                chunk_text TEXT NOT NULL,
                line_number INTEGER,
                FOREIGN KEY(file_id) REFERENCES indexed_files(id) ON DELETE CASCADE
            );
        """)

        # Virtual Table: vec_chunks (assuming 768 dimensions for nomic-embed-text)
        await conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
                chunk_embedding float[768]
            );
        """)

        # Trigger: delete from vec_chunks when semantic_chunks is deleted
        await conn.execute("""
            CREATE TRIGGER IF NOT EXISTS cascade_vec_chunks 
            AFTER DELETE ON semantic_chunks
            BEGIN
                DELETE FROM vec_chunks WHERE rowid = OLD.id;
            END;
        """)

        # Ensure Turns and Artifacts FTS tables are ready for MemoryScribe
        await conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                turn_id, timestamp, user_goal, chat_history
            );
        """)
        await conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS artifacts_fts USING fts5(
                path, category, content
            );
        """)
        await conn.commit()

    @staticmethod
    def serialize_vector(vector: List[float]) -> bytes:
        """Serializes a list of floats into the binary format required by sqlite-vec."""
        return struct.pack(f"{len(vector)}f", *vector)
