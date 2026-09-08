# Citrine v0.3.0
# tests/tools/builtin/test_query_past_sessions.py
# Purpose: Unit tests for atomic past session tools: read_past_session, list_past_sessions, search_past_sessions.

import pytest
from unittest.mock import patch, MagicMock
from src.tools.builtin.memory_ops import list_past_sessions, read_past_session, search_past_sessions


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

