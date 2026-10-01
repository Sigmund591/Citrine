# Citrine v0.5.0
# tests/tools/test_working_memory_ops.py
# Purpose: Unit tests for update_working_memory tool operations, truncation,
#          session handling, and mode switching.

from pathlib import Path

import pytest

from src.tools.builtin.working_memory_ops import (
    MAX_CHARS,
    MAX_ENTRY_CHARS,
    update_working_memory,
)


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
async def test_truncation_snaps_to_clean_bullet_boundary(tool_executor, tmp_path: Path):
    """Truncation cutting mid-bullet must discard the partial prefix and snap to clean '- '."""
    tool_executor.bind_session("test-session-trunc-bullet")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-trunc-bullet" / "working_memory.md"

    # Total chars > 4000. Slicing at [-4000:] will hit inside 'FRAG_PREFIX_'
    prefix = "OLD_NOTES_" * 100  # 1000 chars
    mid_fragment = "- FRAG_PREFIX_SOME_EXTRA_LONG_TEXT_TO_CUT_THROUGH\n"  # cut lands here
    tail_bullets = "- Intact bullet 1\n- Intact bullet 2\n" + ("- Repeat note padding\n" * 150)
    full_text = prefix + mid_fragment + tail_bullets

    res = await update_working_memory(content=full_text, mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert "truncated to last 4000 chars" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    assert len(saved_text) <= MAX_CHARS
    assert saved_text.startswith("- Intact bullet 1")
    assert "FRAG_PREFIX" not in saved_text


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


@pytest.mark.asyncio
async def test_append_truncates_oversized_single_note(tool_executor, tmp_path: Path):
    """An individual append note exceeding MAX_ENTRY_CHARS must be safely truncated per-call."""
    tool_executor.bind_session("test-session-oversized-note")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-oversized-note" / "working_memory.md"

    oversized_content = "Extremely long diagnostic finding " * 50  # 1700 chars > MAX_ENTRY_CHARS (1000)
    res = await update_working_memory(content=oversized_content, mode="append")
    assert "[SYSTEM SUCCESS]" in res
    assert "[truncated]" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    assert saved_text.startswith("- Extremely long diagnostic finding")
    assert saved_text.endswith("[truncated]")
    # Total note length should be bounded around MAX_ENTRY_CHARS (+ markdown prefix/suffix)
    assert len(saved_text) <= MAX_ENTRY_CHARS + 30


@pytest.mark.asyncio
async def test_replace_truncation_snaps_to_clean_sentence_in_prose(tool_executor, tmp_path: Path):
    """Newline-free prose in replace mode must snap to the nearest complete sentence boundary."""
    tool_executor.bind_session("test-session-prose-replace")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-prose-replace" / "working_memory.md"

    # Monolithic single-paragraph prose (no newlines, no bullet prefixes)
    # Total length: 4500 chars > MAX_CHARS (4000)
    # Slicing at [-4000:] cuts 500 chars in, hitting directly inside mid_cut
    prefix = "X" * 480  # 480 chars
    mid_cut = "SLICED_MID_SENTENCE_PART. "  # 26 chars (cut lands 20 chars in, leaves 6 chars 'RT. ')
    retained_sentences = "Retained clean sentence one. " + ("Further detailed observation sentence. " * 100)
    full_prose = prefix + mid_cut + retained_sentences

    res = await update_working_memory(content=full_prose, mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert "truncated to last 4000 chars" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    assert len(saved_text) <= MAX_CHARS
    # Must start cleanly on the first intact sentence after the cut, not mid-sentence fragment
    assert saved_text.startswith("Retained clean sentence one.")
    assert "sliced in the middle" not in saved_text


@pytest.mark.asyncio
async def test_replace_truncation_snaps_to_clean_word_boundary(tool_executor, tmp_path: Path):
    """When no bullet or sentence boundaries exist, truncation must snap to the nearest word boundary."""
    tool_executor.bind_session("test-session-word-replace")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-word-replace" / "working_memory.md"

    # Monolithic prose with words separated by spaces, but NO periods or newlines.
    # Total length: 4407 chars > MAX_CHARS (4000). Cut at [-4000:] lands at offset 407 (inside prefix).
    # NOTE: prefix is 480 chars so the first space (after 'DROPPEDPART' at offset 491) falls at index 84
    # in tail, which strictly satisfies the implementation's `sp_idx < 100` search window constraint.
    prefix = "P" * 480  # 480 chars
    mid_word = "DROPPEDPART REMAINING_WORD "
    tail_words = "ANOTHER_WORD " * 300
    full_text = prefix + mid_word + tail_words

    res = await update_working_memory(content=full_text, mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert "truncated to last 4000 chars" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    assert len(saved_text) <= MAX_CHARS
    # Discarded prefix and partial token, snapping cleanly to the next intact word
    assert saved_text.startswith("REMAINING_WORD ")
    assert "DROPPEDPART" not in saved_text
    assert "P" * 10 not in saved_text


@pytest.mark.asyncio
async def test_replace_truncation_falls_back_to_raw_tail_when_no_delimiters(tool_executor, tmp_path: Path):
    """When text is a single unbroken token with no delimiters, it must fall back cleanly to raw tail."""
    tool_executor.bind_session("test-session-raw-fallback")
    wm_file = tmp_path / ".citrine" / "sessions" / "test-session-raw-fallback" / "working_memory.md"

    # Entire string has no newlines, no bullet marks, no periods, and no spaces.
    prefix_token = "DISCARDEDTOKEN_" * 100  # 1500 chars
    exact_tail = "UNBREAKABLETAIL_" * 250    # 4000 chars == MAX_CHARS
    full_text = prefix_token + exact_tail

    res = await update_working_memory(content=full_text, mode="replace")
    assert "[SYSTEM SUCCESS]" in res
    assert "truncated to last 4000 chars" in res

    saved_text = wm_file.read_text(encoding="utf-8")
    # Must match the exact raw tail slice without crashing or dropping content
    assert saved_text == exact_tail
    assert len(saved_text) == MAX_CHARS
    assert "DISCARDEDTOKEN_" not in saved_text



