# Citrine v0.2.0
# src/memory/database.py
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
from typing import List
import contextlib
import logging

logger = logging.getLogger(__name__)

# Key used to persist the active embedding dimension in _citrine_meta.
_META_KEY_VEC_DIM = "vec_dimensions"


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

    # ── Schema helpers ──────────────────────────────────────────────────

    def _configured_vec_dimensions(self) -> int:
        """Read the desired embedding dimension from config (default 768)."""
        from src.core import config as citrine_config
        return int(citrine_config.get("memory.semantic.embedding_dimensions", 768))

    async def _get_stored_vec_dimensions(self, conn: aiosqlite.Connection) -> int | None:
        """Return the dimension recorded in _citrine_meta, or None if unset."""
        try:
            async with conn.execute(
                "SELECT value FROM _citrine_meta WHERE key = ?",
                (_META_KEY_VEC_DIM,),
            ) as cursor:
                row = await cursor.fetchone()
                return int(row["value"]) if row else None
        except Exception:
            # Table doesn't exist yet — first run.
            return None

    async def _set_stored_vec_dimensions(self, conn: aiosqlite.Connection, dim: int) -> None:
        """Persist the active dimension in _citrine_meta."""
        await conn.execute(
            "INSERT OR REPLACE INTO _citrine_meta (key, value) VALUES (?, ?)",
            (_META_KEY_VEC_DIM, str(dim)),
        )

    async def _rebuild_vector_tables(self, conn: aiosqlite.Connection, dim: int) -> None:
        """Drop and recreate all vector-related tables for a new dimension.

        This invalidates the entire semantic index — a full re-sync
        (via ``SemanticSearchManager.sync_index()``) is required afterward.
        """
        logger.warning(
            "Embedding dimension changed to %d — rebuilding vector tables. "
            "Run sync_semantic_index to re-populate.", dim
        )
        # Order matters: drop dependents first.
        await conn.execute("DROP TRIGGER IF EXISTS cascade_vec_chunks")
        await conn.execute("DROP TABLE IF EXISTS vec_chunks")
        await conn.execute("DELETE FROM semantic_chunks")
        await conn.execute("DELETE FROM indexed_files")

    # ── Main schema entry-point ─────────────────────────────────────────

    async def _init_schema(self, conn: aiosqlite.Connection):
        configured_dim = self._configured_vec_dimensions()

        # Metadata table — lightweight key/value store for schema versioning.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS _citrine_meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)

        # Check for dimension mismatch against previous runs.
        stored_dim = await self._get_stored_vec_dimensions(conn)
        if stored_dim is not None and stored_dim != configured_dim:
            await self._rebuild_vector_tables(conn, configured_dim)

        # Persist the active dimension so future runs can detect changes.
        await self._set_stored_vec_dimensions(conn, configured_dim)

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

        # Virtual Table: vec_chunks — dimension driven by config.
        await conn.execute(f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
                chunk_embedding float[{configured_dim}]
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
