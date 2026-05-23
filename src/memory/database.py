import sqlite3
import sqlite_vec
import struct
from pathlib import Path
from typing import List

class DatabaseManager:
    def __init__(self, workspace_root: Path):
        self.db_dir = workspace_root / ".citrine" / "memory"
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.db_dir / "citrine_memory.db"
        
        self.conn = self._get_connection()
        self._init_schema()

    def _get_connection(self) -> sqlite3.Connection:
        # Create connection
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        
        # Load sqlite-vec extension
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        
        # Pragmas for performance, concurrency, and integrity
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        
        return conn

    def _init_schema(self):
        with self.conn:
            # Table: indexed_files
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS indexed_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                    mtime REAL NOT NULL
                );
            """)
            
            # Table: semantic_chunks
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS semantic_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id INTEGER NOT NULL,
                    chunk_text TEXT NOT NULL,
                    line_number INTEGER,
                    FOREIGN KEY(file_id) REFERENCES indexed_files(id) ON DELETE CASCADE
                );
            """)
            
            # Virtual Table: vec_chunks (assuming 768 dimensions for nomic-embed-text)
            self.conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
                    chunk_embedding float[768]
                );
            """)
            
            # Trigger: delete from vec_chunks when semantic_chunks is deleted
            self.conn.execute("""
                CREATE TRIGGER IF NOT EXISTS cascade_vec_chunks 
                AFTER DELETE ON semantic_chunks
                BEGIN
                    DELETE FROM vec_chunks WHERE rowid = OLD.id;
                END;
            """)
            
            # Ensure Turns and Artifacts FTS tables are ready for MemoryScribe
            self.conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                    turn_id, timestamp, user_goal, chat_history
                );
            """)
            self.conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS artifacts_fts USING fts5(
                    path, category, content
                );
            """)

    @staticmethod
    def serialize_vector(vector: List[float]) -> bytes:
        """Serializes a list of floats into the binary format required by sqlite-vec."""
        return struct.pack(f"{len(vector)}f", *vector)
