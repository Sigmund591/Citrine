# Citrine v0.3.0
# tests/tools/test_working_memory_ops.py
# Purpose: Unit tests for update_working_memory tool operations, truncation,
#          session handling, and mode switching.

import pytest
from pathlib import Path
from src.tools.builtin.working_memory_ops import update_working_memory, MAX_CHARS


@pytest.mark.asyncio
async def test_no_active_session_returns_error(tool_executor):
    """Calling update_working_memory without a bound session must return an error."""
    tool_executor.session_id = None
    res = await update_working_memory(content="Testing without session", mode="append")
    assert "[ERROR]" in res
    assert "No active session" in res


@pytest.mark.asyncio
async def test_append_accumulates_bullet_points(tool_executor, tmp_path: Path):
    """mode='append' must create bullet points and accumulate entries across calls."""
    tool_executor.bind_session("test-session-1")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-1" / "working_memory.md"

    res1 = await update_working_memory(content="Initial observation: config missing", mode="append")
    assert "[SYSTEM SUCCESS]" in res1
    assert "--- Working Memory ---" in res1
    assert "- Initial observation: config missing" in res1
    assert wm_file.exists()
    assert wm_file.read_text(encoding="utf-8") == "- Initial observation: config missing"

    res2 = await update_working_memory(content="Ruled out auth issue", mode="append")
    assert "[SYSTEM SUCCESS]" in res2
    expected = "- Initial observation: config missing\n- Ruled out auth issue"
    assert expected in res2
    assert wm_file.read_text(encoding="utf-8") == expected


@pytest.mark.asyncio
async def test_replace_overwrites_content(tool_executor, tmp_path: Path):
    """mode='replace' completely replaces existing notes with new content."""
    tool_executor.bind_session("test-session-2")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-2" / "working_memory.md"

    await update_working_memory(content="Old stale notes", mode="replace")
    assert wm_file.read_text(encoding="utf-8") == "Old stale notes"

    res = await update_working_memory(content="Consolidated findings: bug in loop", mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert wm_file.read_text(encoding="utf-8") == "Consolidated findings: bug in loop"


@pytest.mark.asyncio
async def test_clear_wipes_content(tool_executor, tmp_path: Path):
    """mode='clear' empties the working memory file."""
    tool_executor.bind_session("test-session-3")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-3" / "working_memory.md"

    await update_working_memory(content="Some active thoughts", mode="replace")
    assert len(wm_file.read_text(encoding="utf-8")) > 0

    res = await update_working_memory(mode="clear")
    assert "[SYSTEM SUCCESS]" in res
    assert "cleared" in res.lower()
    assert wm_file.read_text(encoding="utf-8") == ""


@pytest.mark.asyncio
async def test_truncation_keeps_tail_not_head(tool_executor, tmp_path: Path):
    """Truncation beyond MAX_CHARS must retain the most recent tail content."""
    tool_executor.bind_session("test-session-4")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-4" / "working_memory.md"

    dropped_prefix = "DROPPED_" * 250   # 2000 chars
    tail_content = "LATEST_TAIL_" * 350 # 4200 chars
    combined = dropped_prefix + tail_content  # 6200 chars > MAX_CHARS (4000)

    res = await update_working_memory(content=combined, mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert "truncated to last 4000 chars" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    assert len(saved_text) == MAX_CHARS
    assert saved_text.endswith("LATEST_TAIL_")
    assert "DROPPED_" not in saved_text


@pytest.mark.asyncio
async def test_read_mode_returns_content_without_mutation(tool_executor, tmp_path: Path):
    """mode='read' or empty content returns current working memory without modifying file."""
    tool_executor.bind_session("test-session-5")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-5" / "working_memory.md"

    # Initially empty
    res_empty = await update_working_memory(mode="read")
    assert "Working memory is empty" in res_empty

    # Write notes
    await update_working_memory(content="Note A", mode="append")

    # Read via mode='read'
    res_read = await update_working_memory(mode="read")
    assert "[SYSTEM SUCCESS]" in res_read
    assert "--- Working Memory ---" in res_read
    assert "- Note A" in res_read

    # Read via default mode='append' with empty content
    res_empty_content = await update_working_memory(content="", mode="append")
    assert "- Note A" in res_empty_content
    # File content unchanged
    assert wm_file.read_text(encoding="utf-8") == "- Note A"

