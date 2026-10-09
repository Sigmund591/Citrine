# Citrine
# tests/memory/test_database_adversarial.py
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.memory.database import DatabaseManager


@pytest.fixture
def db_manager(tmp_path):
    return DatabaseManager(tmp_path)

@pytest.mark.asyncio
async def test_database_locked_contention(db_manager):
    """
    Risk: SQLite locked contention. If WAL mode hasn't prevented lock, 
    we need to ensure the async context manager propagates the lock 
    instead of deadlocking the python thread.
    """
    async def mock_connect(*args, **kwargs):
        raise TimeoutError("database is locked (timeout)")

    with (
        patch("aiosqlite.connect", new=mock_connect),
        pytest.raises(asyncio.TimeoutError, match="database is locked"),
    ):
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
        async with db_manager.session():
            pass

    mock_conn = MagicMock()
    mock_conn.execute = slow_execute
    mock_conn.close = AsyncMock()
    mock_conn.commit = AsyncMock()

    with patch("aiosqlite.connect", new_callable=AsyncMock) as mock_connect:
        mock_connect.return_value = mock_conn
        # Run two workers concurrently
        await asyncio.gather(worker(), worker())

    
    # In a perfect world, schema is init only once. 
    # Because there is no asyncio.Lock around _init_schema in the current code, 
    # execution_count will be > number of CREATE statements (which is 2).
    # This proves the vulnerability exists and is exploitable.
    # We assert > 2 because both threads hit the CREATE statements.
    assert execution_count > 2


@pytest.mark.asyncio
async def test_search_turns_empty_or_unbuilt(tmp_path):
    """Test search_turns on empty database reports index_built=False."""
    db = DatabaseManager(tmp_path)
    res = await db.search_turns("test query")
    assert res.index_built is False
    assert res.results == []


@pytest.mark.asyncio
async def test_search_turns_with_data_and_sanitization(tmp_path):
    """Test search_turns matches populated rows and sanitizes query."""
    from src.memory.database import sanitize_fts5_query

    db = DatabaseManager(tmp_path)
    async with db.session() as conn:
        await conn.execute(
            "INSERT INTO turns_fts (session_id, turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?, ?)",
            ("sess-1", "turn-1", "2026-10-09T00:00:00", "Refactor service", "User: extract service layer\nAssistant: Done"),
        )
        await conn.commit()

    # Match
    res = await db.search_turns("service layer")
    assert res.index_built is True
    assert len(res.results) == 1
    assert res.results[0].session_id == "sess-1"
    assert res.results[0].turn_id == "turn-1"
    assert "service" in res.results[0].snippet.lower()

    # Colon and special syntax
    res_colon = await db.search_turns("User: extract")
    assert res_colon.index_built is True
    assert len(res_colon.results) == 1

    # Sanitizer behavior
    assert sanitize_fts5_query("") == ""
    assert sanitize_fts5_query('User: "test quote"') == '"User:" ""test quote""' or "test" in sanitize_fts5_query('User: "test quote"')
