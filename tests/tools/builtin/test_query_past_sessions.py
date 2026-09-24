# Citrine v0.3.0
# tests/tools/builtin/test_query_past_sessions.py
# Purpose: Unit tests for atomic past session tools: read_past_session, list_past_sessions, search_past_sessions.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.memory_ops import (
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

    with patch("src.tools.builtin.memory_ops.get_executor", return_value=executor):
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

    with patch("src.tools.builtin.memory_ops.get_executor", return_value=executor):
        res = await list_past_sessions(limit=10)

    assert "20260813_010000 (1 turn): \"Research GGUF models\"" in res
    assert "20260813_020000 (2 turns): \"Optimize tool schemas\"" in res
    assert "active_session_999" not in res


@pytest.mark.asyncio
async def test_search_past_sessions_empty_query(tmp_path):
    """Test search_past_sessions errors on empty query."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.memory_ops.get_executor", return_value=executor):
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

    with patch("src.tools.builtin.memory_ops.get_executor", return_value=executor):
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
        patch("src.tools.builtin.memory_ops.get_executor", return_value=executor),
        patch("src.memory.database.DatabaseManager._init_schema"),
    ):
        res = await search_past_sessions(query="anything")
        assert "[SYSTEM NOTICE] Search index not yet built." in res


