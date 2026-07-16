# Citrine v0.2.0
# tests/memory/test_database_adversarial.py
# Version: 1
import pytest
import asyncio
from unittest.mock import patch, MagicMock, AsyncMock
from pathlib import Path
from src.memory.database import DatabaseManager

@pytest.fixture
def db_manager(tmp_path):
    return DatabaseManager(tmp_path)

@pytest.mark.asyncio
async def test_sqlite_vec_load_failure(db_manager, caplog):
    """
    Risk: If sqlite-vec is missing or fails to load, the database should gracefully continue 
    (though vector search will fail later, the connection shouldn't completely crash).
    """
    import logging
    caplog.set_level(logging.INFO)
    async def mock_execute(query, *args, **kwargs):
        if "load_extension" in query:
            raise Exception("sqlite-vec missing library")
        return MagicMock()

    with patch("aiosqlite.connect", new_callable=AsyncMock) as mock_connect:
        mock_conn = MagicMock()
        mock_conn.execute = mock_execute
        # AsyncMocks
        mock_conn.enable_load_extension = AsyncMock()
        mock_conn.close = AsyncMock()
        mock_conn.commit = AsyncMock()
        
        mock_connect.return_value = mock_conn
        
        async with db_manager.session() as conn:
            assert conn == mock_conn

        # Check if it logged the error instead of crashing
        assert "Failed to load sqlite-vec: sqlite-vec missing library" in caplog.text

@pytest.mark.asyncio
async def test_database_locked_contention(db_manager):
    """
    Risk: SQLite locked contention. If WAL mode hasn't prevented lock, 
    we need to ensure the async context manager propagates the lock 
    instead of deadlocking the python thread.
    """
    async def mock_connect(*args, **kwargs):
        raise asyncio.TimeoutError("database is locked (timeout)")

    with patch("aiosqlite.connect", new=mock_connect):
        with pytest.raises(asyncio.TimeoutError, match="database is locked"):
            async with db_manager.session():
                pass

@pytest.mark.asyncio
async def test_concurrent_schema_initialization_race(tmp_path):
    """
    Risk: Race condition in `_init_schema`. If two async tasks try to open a session 
    at the exact same time before `_schema_initialized` is True, they will both try 
    to create tables, which might lead to SQLite lock contention or redundant work.
    We simulate `execute` delaying so they both pass the `if not self._schema_initialized` check.
    """
    db_manager = DatabaseManager(tmp_path)
    
    execution_count = 0
    async def slow_execute(query, *args, **kwargs):
        nonlocal execution_count
        if "CREATE" in query:
            execution_count += 1
            await asyncio.sleep(0.1) # Simulate slow schema generation
        return MagicMock()
        
    async def worker():
        from unittest.mock import AsyncMock
        with patch("aiosqlite.connect", new_callable=AsyncMock) as mock_connect:
            mock_conn = MagicMock()
            mock_conn.execute = slow_execute
            mock_conn.enable_load_extension = AsyncMock()
            mock_conn.close = AsyncMock()
            mock_conn.commit = AsyncMock()
            mock_connect.return_value = mock_conn
            
            async with db_manager.session() as conn:
                pass
                
    # Run two workers concurrently
    await asyncio.gather(worker(), worker())
    
    # In a perfect world, schema is init only once. 
    # Because there is no asyncio.Lock around _init_schema in the current code, 
    # execution_count will be > number of CREATE statements (which is 6).
    # This proves the vulnerability exists and is exploitable.
    # We assert > 6 because both threads hit the CREATE statements.
    assert execution_count > 6
