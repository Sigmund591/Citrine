# Citrine v0.1.0
# src/memory/database.py
# Version: 1
# Purpose: Manages SQLite database for persistent memory and file indexing, including FTS5 for search and vector storage.

import aiosqlite
import sqlite_vec
import struct
from pathlib import Path
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)


class DatabaseManager:
    conn: Optional[aiosqlite.Connection]

    def __init__(self, workspace_root: Path):
        self.db_dir = workspace_root / ".citrine" / "memory"
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.db_dir / "citrine_memory.db"
        self.conn = None

    async def connect(self):
        if self.conn is None:
            self.conn = await aiosqlite.connect(self.db_path, timeout=20.0)
            self.conn.row_factory = aiosqlite.Row

            # Load sqlite-vec extension
            await self.conn.enable_load_extension(True)
            try:
                await self.conn.execute(
                    f"SELECT load_extension('{sqlite_vec.loadable_path()}')"
                )
            except Exception as e:
                logger.error(f"Failed to load sqlite-vec: {e}")
            await self.conn.enable_load_extension(False)

            # Pragmas for performance, concurrency, and integrity
            await self.conn.execute("PRAGMA journal_mode=WAL;")
            await self.conn.execute("PRAGMA synchronous=NORMAL;")
            await self.conn.execute("PRAGMA foreign_keys=ON;")

            await self._init_schema()

    async def close(self):
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _init_schema(self):
        assert self.conn is not None
        # Table: indexed_files
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS indexed_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT UNIQUE NOT NULL,
                mtime REAL NOT NULL
            );
        """)

        # Table: semantic_chunks
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS semantic_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                chunk_text TEXT NOT NULL,
                line_number INTEGER,
                FOREIGN KEY(file_id) REFERENCES indexed_files(id) ON DELETE CASCADE
            );
        """)

        # Virtual Table: vec_chunks (assuming 768 dimensions for nomic-embed-text)
        await self.conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
                chunk_embedding float[768]
            );
        """)

        # Trigger: delete from vec_chunks when semantic_chunks is deleted
        await self.conn.execute("""
            CREATE TRIGGER IF NOT EXISTS cascade_vec_chunks 
            AFTER DELETE ON semantic_chunks
            BEGIN
                DELETE FROM vec_chunks WHERE rowid = OLD.id;
            END;
        """)

        # Ensure Turns and Artifacts FTS tables are ready for MemoryScribe
        await self.conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                turn_id, timestamp, user_goal, chat_history
            );
        """)
        await self.conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS artifacts_fts USING fts5(
                path, category, content
            );
        """)
        await self.conn.commit()

    @staticmethod
    def serialize_vector(vector: List[float]) -> bytes:
        """Serializes a list of floats into the binary format required by sqlite-vec."""
        return struct.pack(f"{len(vector)}f", *vector)
