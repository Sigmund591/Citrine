# Citrine
# tests/tools/test_session_context.py
# Purpose: Unit tests for ContextVar-backed session scoping and concurrent session isolation.

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.tools.builtin.plan_ops import plan
from src.tools.builtin.scratchpad_ops import update_scratchpad
from src.tools.workspace_context import get_executor, session_scope


def _create_mock_scribe(workspace_root: Path, session_id: str):
    scribe = MagicMock()
    scribe.session_id = session_id
    scribe.session_dir = workspace_root / ".citrine" / "sessions" / session_id
    scribe.session_dir.mkdir(parents=True, exist_ok=True)
    return scribe


def test_session_scope_basic(workspace_context, tmp_path):
    """Test that session_scope scopes session_id and session_dir without a scribe."""
    assert workspace_context.session_id is None
    assert workspace_context.get_session_dir() is None

    with session_scope("sess_1"):
        assert workspace_context.session_id == "sess_1"
        expected_dir = tmp_path / ".citrine" / "sessions" / "sess_1"
        assert workspace_context.get_session_dir() == expected_dir

    # Exiting scope restores previous state
    assert workspace_context.session_id is None
    assert workspace_context.get_session_dir() is None


def test_session_scope_with_scribe(workspace_context, tmp_path):
    """Test that session_scope defers canonical session_dir to the active scribe."""
    scribe = _create_mock_scribe(tmp_path, "sess_scribe")

    with session_scope("sess_scribe", scribe):
        assert workspace_context.session_id == "sess_scribe"
        assert workspace_context.get_session_dir() == scribe.session_dir

    assert workspace_context.session_id is None
    assert workspace_context.get_session_dir() is None


def test_session_scope_fallback_compatibility(workspace_context, tmp_path):
    """Test that bind_session acts as fallback when outside session_scope."""
    base_scribe = _create_mock_scribe(tmp_path, "base_session")
    workspace_context.bind_session("base_session", base_scribe)

    assert workspace_context.session_id == "base_session"
    assert workspace_context.get_session_dir() == base_scribe.session_dir

    override_scribe = _create_mock_scribe(tmp_path, "override_session")
    with session_scope("override_session", override_scribe):
        assert workspace_context.session_id == "override_session"
        assert workspace_context.get_session_dir() == override_scribe.session_dir

    # Restores bound fallback
    assert workspace_context.session_id == "base_session"
    assert workspace_context.get_session_dir() == base_scribe.session_dir


@pytest.mark.asyncio
async def test_session_scope_async_to_thread(workspace_context, tmp_path):
    """Test that ContextVar session state propagates into asyncio.to_thread worker threads."""
    scribe = _create_mock_scribe(tmp_path, "thread_session")

    with session_scope("thread_session", scribe):
        def _read_in_thread():
            ex = get_executor()
            return ex.session_id, ex.get_session_dir()

        sid, sdir = await asyncio.to_thread(_read_in_thread)
        assert sid == "thread_session"
        assert sdir == scribe.session_dir


@pytest.mark.asyncio
async def test_concurrent_sessions_tool_isolation(workspace_context, tmp_path):
    """Test that two concurrent async tasks writing plans and scratchpads never collide."""
    scribe_a = _create_mock_scribe(tmp_path, "session_A")
    scribe_b = _create_mock_scribe(tmp_path, "session_B")

    async def task_a():
        with session_scope("session_A", scribe_a):
            await asyncio.sleep(0.02)
            res_p = await plan(content="# Architecture Plan A")
            assert "[SYSTEM SUCCESS]" in res_p
            await asyncio.sleep(0.02)
            res_sp = await update_scratchpad(content="Note for Session A", mode="append")
            assert "[SYSTEM SUCCESS]" in res_sp
            await asyncio.sleep(0.01)

    async def task_b():
        with session_scope("session_B", scribe_b):
            await asyncio.sleep(0.01)
            res_p = await plan(content="# Architecture Plan B")
            assert "[SYSTEM SUCCESS]" in res_p
            await asyncio.sleep(0.02)
            res_sp = await update_scratchpad(content="Note for Session B", mode="append")
            assert "[SYSTEM SUCCESS]" in res_sp
            await asyncio.sleep(0.02)

    await asyncio.gather(task_a(), task_b())

    plan_a = (scribe_a.session_dir / "plan.md").read_text(encoding="utf-8")
    plan_b = (scribe_b.session_dir / "plan.md").read_text(encoding="utf-8")
    sp_a = (scribe_a.session_dir / "scratchpad.md").read_text(encoding="utf-8")
    sp_b = (scribe_b.session_dir / "scratchpad.md").read_text(encoding="utf-8")

    assert "# Architecture Plan A" in plan_a
    assert "Plan B" not in plan_a

    assert "# Architecture Plan B" in plan_b
    assert "Plan A" not in plan_b

    assert "Note for Session A" in sp_a
    assert "Note for Session B" not in sp_a

    assert "Note for Session B" in sp_b
    assert "Note for Session A" not in sp_b
