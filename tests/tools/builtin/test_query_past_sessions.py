# Citrine
# tests/tools/builtin/test_query_past_sessions.py
# Purpose: Unit tests for atomic past session tools: read_past_session, list_past_sessions, search_past_sessions.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.session_ops import (
    list_past_sessions,
    read_past_session,
    search_past_sessions,
)


def _make_executor(tmp_path):
    executor = MagicMock()
    executor.workspace_root = tmp_path
    executor.session_id = "active_session_123"
    return executor


@pytest.mark.asyncio
async def test_read_past_session(tmp_path):
    """Test reading a past session returns the turn.md content (User and Assistant exchange)."""
    executor = _make_executor(tmp_path)

    # Create dummy past session directory
    sessions_dir = tmp_path / ".citrine" / "sessions"
    past_session = sessions_dir / "20260813_022334"
    turns_dir = past_session / "turns" / "turn_2026-08-13_0223_abc123"
    turns_dir.mkdir(parents=True, exist_ok=True)

    turn_md_content = (
        "# Turn abc123\n"
        "**User Goal:** Review tool schemas\n\n"
        "### [TURN 01] User\nReview tool schemas available\n\n"
        "### [TURN 01] Assistant\nHere is my meta-analysis report..."
    )
    (turns_dir / "turn.md").write_text(turn_md_content, encoding="utf-8")

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await read_past_session(offset=1)

    assert "Previous Session: 20260813_022334" in res
    assert "Session Conversational History" in res
    assert "Review tool schemas available" in res
    assert "Here is my meta-analysis report..." in res


@pytest.mark.asyncio
async def test_list_past_sessions(tmp_path):
    """Test listing past sessions includes turn counts and prompt titles while excluding active session."""
    executor = _make_executor(tmp_path)
    executor.session_id = "active_session_999"

    sessions_dir = tmp_path / ".citrine" / "sessions"
    s1 = sessions_dir / "20260813_010000"
    (s1 / "turns" / "turn_1").mkdir(parents=True, exist_ok=True)
    (s1 / "turns" / "turn_1" / "turn.md").write_text("**User Goal:** Research GGUF models", encoding="utf-8")

    s2 = sessions_dir / "20260813_020000"
    (s2 / "turns" / "turn_1").mkdir(parents=True, exist_ok=True)
    (s2 / "turns" / "turn_1" / "turn.md").write_text("**User Goal:** Optimize tool schemas", encoding="utf-8")
    (s2 / "turns" / "turn_2").mkdir(parents=True, exist_ok=True)

    (sessions_dir / "active_session_999").mkdir(parents=True, exist_ok=True)

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await list_past_sessions(limit=10)

    assert "20260813_010000 (1 turn): \"Research GGUF models\"" in res
    assert "20260813_020000 (2 turns): \"Optimize tool schemas\"" in res
    assert "active_session_999" not in res


@pytest.mark.asyncio
async def test_search_past_sessions_empty_query(tmp_path):
    """Test search_past_sessions errors on empty query."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await search_past_sessions(query="")
    assert "[ERROR]" in res


@pytest.mark.asyncio
async def test_search_past_sessions_live_fts_match(tmp_path):
    """Verify live SQLite FTS5 search returns ranked turns with highlight snippets."""
    from src.memory.database import DatabaseManager

    executor = _make_executor(tmp_path)
    db = DatabaseManager(tmp_path)

    # Populate real turns_fts rows
    async with db.session() as conn:
        await conn.execute(
            "INSERT INTO turns_fts (turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?)",
            (
                "turn-001",
                "2026-09-20T10:00:00",
                "Fix SQLite lock contention",
                "User: The database is locked under WAL mode.\nAssistant: Applying PRAGMA busy_timeout.",
            ),
        )
        await conn.execute(
            "INSERT INTO turns_fts (turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?)",
            (
                "turn-002",
                "2026-09-20T11:00:00",
                "Refactor UI widgets",
                "User: Update the button styles.\nAssistant: Refactoring textual widgets.",
            ),
        )
        await conn.commit()

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        # 1. Matching search
        res = await search_past_sessions(query="contention")
        assert "=== SESSION SEARCH RESULTS FOR: 'contention' ===" in res
        assert "[Turn turn-001]" in res
        assert "[contention]" in res

        # 2. Non-matching search
        res_empty = await search_past_sessions(query="nonexistent_keyword")
        assert "No results found in past sessions for 'nonexistent_keyword'." in res_empty

        # 3. Query with colon (formerly triggered 'no such column' error and fake unbuilt index notice)
        res_colon = await search_past_sessions(query="User: The database")
        assert "=== SESSION SEARCH RESULTS FOR: 'User: The database' ===" in res_colon
        assert "[Turn turn-001]" in res_colon

        # 4. Query with boolean keywords and unbalanced quotes
        res_syntax = await search_past_sessions(query='AND OR NOT "unclosed')
        assert "No results found" in res_syntax or "SESSION SEARCH RESULTS" in res_syntax
        assert "Search index not yet built" not in res_syntax

        # 5. Query with brackets and special characters
        res_brackets = await search_past_sessions(query="[PRAGMA busy_timeout]")
        assert "=== SESSION SEARCH RESULTS FOR: '[PRAGMA busy_timeout]' ===" in res_brackets
        assert "[Turn turn-001]" in res_brackets


@pytest.mark.asyncio
async def test_search_past_sessions_uninitialized_index_notice(tmp_path):
    """Verify genuine missing table returns index unbuilt notice."""
    executor = _make_executor(tmp_path)
    # Database exists but tables have not been created
    with (
        patch("src.tools.builtin.session_ops.get_executor", return_value=executor),
        patch("src.memory.database.DatabaseManager._init_schema"),
    ):
        res = await search_past_sessions(query="anything")
        assert "[SYSTEM NOTICE] Search index not yet built." in res


@pytest.mark.asyncio
async def test_search_and_read_roundtrip_by_session_and_turn(tmp_path):
    """Verify search returns session_id, and read_past_session works with session_id or turn_id."""
    from src.memory.database import DatabaseManager

    executor = _make_executor(tmp_path)
    session_id = "20260920_100000"
    turn_id = "turn-uuid-abc-999"

    # Setup session on disk
    turns_dir = tmp_path / ".citrine" / "sessions" / session_id / "turns" / f"turn_2026-09-20_100000_{turn_id}"
    turns_dir.mkdir(parents=True, exist_ok=True)
    (turns_dir / "turn.md").write_text("# Turn Header\nUser: We investigated the connection pool deadlock.", encoding="utf-8")

    db = DatabaseManager(tmp_path)
    async with db.session() as conn:
        await conn.execute(
            "INSERT INTO turns_fts (session_id, turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?, ?)",
            (session_id, turn_id, "2026-09-20T10:00:00", "Investigate connection pool", "connection pool deadlock"),
        )
        await conn.commit()

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        # 1. Search returns both session and turn
        search_res = await search_past_sessions(query="deadlock")
        assert f"Session {session_id} | Turn {turn_id}" in search_res

        # 2. Read by session_id
        read_by_sess = await read_past_session(session_id=session_id)
        assert f"Previous Session: {session_id}" in read_by_sess
        assert "We investigated the connection pool deadlock." in read_by_sess

        # 3. Read directly by turn_id (fallback resolution)
        read_by_turn = await read_past_session(session_id=turn_id)
        assert f"Previous Session: {session_id}" in read_by_turn
        assert "We investigated the connection pool deadlock." in read_by_turn


@pytest.mark.asyncio
async def test_search_past_sessions_empty_database_returns_notice(tmp_path):
    """Verify an empty database (0 records) returns the unbuilt index notice without mocking schema."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await search_past_sessions(query="anything")
        assert "[SYSTEM NOTICE] Search index not yet built." in res


@pytest.mark.asyncio
async def test_search_past_sessions_null_byte_query(tmp_path):
    """Verify search handles strings with null bytes without crashing."""
    from src.memory.database import DatabaseManager

    executor = _make_executor(tmp_path)
    db = DatabaseManager(tmp_path)
    async with db.session() as conn:
        await conn.execute(
            "INSERT INTO turns_fts (session_id, turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?, ?)",
            ("sess1", "turn1", "2026-09-20T10:00:00", "goal", "binary data stream"),
        )
        await conn.commit()

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await search_past_sessions(query="binary\x00data")
        assert "SESSION SEARCH RESULTS FOR: 'binary\x00data'" in res
        assert "Turn turn1" in res


@pytest.mark.asyncio
async def test_turn_chronological_ordering_within_same_minute(tmp_path):
    """Verify turns created within the same minute are sorted chronologically by mtime, not by random UUID."""
    executor = _make_executor(tmp_path)
    session_id = "20260920_120000"
    turns_dir = tmp_path / ".citrine" / "sessions" / session_id / "turns"

    # Turn 1 has UUID starting with 'z' but created earlier
    t1 = turns_dir / "turn_2026-09-20_1200_z999"
    t1.mkdir(parents=True, exist_ok=True)
    (t1 / "turn.md").write_text("# Turn 1\n**User Goal:** First Turn Goal", encoding="utf-8")
    import asyncio
    await asyncio.sleep(0.02)

    # Turn 2 has UUID starting with 'a' but created later
    t2 = turns_dir / "turn_2026-09-20_1200_a000"
    t2.mkdir(parents=True, exist_ok=True)
    (t2 / "turn.md").write_text("# Turn 2\n**User Goal:** Second Turn Goal", encoding="utf-8")

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await read_past_session(session_id=session_id)
        idx_t1 = res.find("First Turn Goal")
        idx_t2 = res.find("Second Turn Goal")
        assert idx_t1 != -1 and idx_t2 != -1
        assert idx_t1 < idx_t2, "Turn 1 must be presented before Turn 2 chronologically"


@pytest.mark.asyncio
async def test_search_past_sessions_db_locked_does_not_mask_as_unbuilt(tmp_path):
    """Verify non-table SQLite operational errors (e.g. database locked) surface as errors rather than unbuilt index notices."""
    import sqlite3

    executor = _make_executor(tmp_path)
    with (
        patch("src.tools.builtin.session_ops.get_executor", return_value=executor),
        patch("src.memory.database.DatabaseManager.session") as mock_session,
    ):
        mock_session.side_effect = sqlite3.OperationalError("database is locked")
        res = await search_past_sessions(query="test")
        assert "[ERROR] Search failed: database is locked" in res
        assert "Search index not yet built" not in res


@pytest.mark.asyncio
async def test_search_past_sessions_whitespace_and_empty_queries(tmp_path):
    """Verify empty and whitespace-only queries return validation error without querying SQLite."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res_empty = await search_past_sessions(query="")
        assert "[ERROR] Must provide 'query'" in res_empty

        res_ws = await search_past_sessions(query="    ")
        assert "[ERROR] Must provide 'query'" in res_ws

        res_quotes = await search_past_sessions(query='""')
        assert "No results found in past sessions for '\"\"'." in res_quotes


@pytest.mark.parametrize("adversarial_input", [
    '""',
    '"""',
    '   ',
    '   "   "   ',
    '*',
    '***',
    '-',
    '^',
    'NEAR(a, b, 10)',
    'column:value',
    '()',
    '{}',
    '[]',
    'a OR b AND NOT c',
    '"unclosed',
    'unclosed"',
])
def test_sanitize_fts5_query_grammar_resilience(adversarial_input):
    """Verify adversarial syntax inputs are safely sanitized and execute against FTS5 without OperationalError."""
    import sqlite3

    from src.tools.builtin.session_ops import _sanitize_fts5_query

    safe = _sanitize_fts5_query(adversarial_input)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(content);")

    if safe:
        cursor = conn.execute("SELECT * FROM t WHERE t MATCH ?", (safe,))
        assert cursor.fetchall() == []
    else:
        assert safe == ""


@pytest.mark.asyncio
async def test_list_past_sessions_legacy_v1_chat_history(tmp_path):
    """Verify list_past_sessions extracts title from legacy v1 flat-list chat_history.json when turn.md is absent."""
    import json

    executor = _make_executor(tmp_path)
    sessions_dir = tmp_path / ".citrine" / "sessions"
    s1 = sessions_dir / "20260810_010000"
    turn_dir = s1 / "turns" / "turn_1"
    turn_dir.mkdir(parents=True, exist_ok=True)

    # Legacy v1 flat-list format
    v1_history = [
        {"role": "user", "content": "Analyze legacy v1 logs", "turn": 1},
        {"role": "assistant", "content": "Analyzing...", "turn": 1},
    ]
    (turn_dir / "chat_history.json").write_text(json.dumps(v1_history), encoding="utf-8")

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res = await list_past_sessions(limit=5)

    assert "20260810_010000 (1 turn): \"Analyze legacy v1 logs\"" in res


@pytest.mark.asyncio
async def test_read_past_session_blocks_path_traversal_and_active_session(tmp_path):
    """Regression: read_past_session must reject path traversal in session_id and block active session."""
    executor = _make_executor(tmp_path)
    executor.session_id = "20260810_020000"

    sessions_dir = tmp_path / ".citrine" / "sessions"
    (sessions_dir / "20260810_010000").mkdir(parents=True, exist_ok=True)
    (sessions_dir / "20260810_020000").mkdir(parents=True, exist_ok=True)
    (tmp_path / "plan.md").write_text("OUTSIDE_SESSIONS_SECRET_PLAN", encoding="utf-8")

    with patch("src.tools.builtin.session_ops.get_executor", return_value=executor):
        res_traversal = await read_past_session(session_id="../..")
        assert "[ERROR]" in res_traversal
        assert "OUTSIDE_SESSIONS_SECRET_PLAN" not in res_traversal

        res_active = await read_past_session(session_id="20260810_020000")
        assert "[ERROR]" in res_active






