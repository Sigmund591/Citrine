# Citrine v0.0.1
# tests/test_memory_scribe.py
# Version: 1
# Purpose: Verifies MemoryScribe session writing, state persistence, and artifact creation.

import json
import os
import time
import pytest
from pathlib import Path
from src.memory.memory_scribe import MemoryScribe


@pytest.fixture
def scribe(tmp_path):
    return MemoryScribe(workspace_root=tmp_path, session_id="test_session")


# ---------------------------------------------------------------------------
# __init__ — directory and file bootstrap
# ---------------------------------------------------------------------------

def test_init_creates_memory_directories(tmp_path):
    MemoryScribe(workspace_root=tmp_path, session_id="test_session")
    assert (tmp_path / ".citrine" / "memory" / "sessions" / "test_session" / "turns").is_dir()
    assert (tmp_path / ".citrine" / "memory").is_dir()


def test_init_creates_index_md(tmp_path):
    MemoryScribe(workspace_root=tmp_path, session_id="test_session")
    index = tmp_path / ".citrine" / "memory" / "INDEX.md"
    assert index.exists()
    assert "Master Memory Index" in index.read_text(encoding="utf-8")


def test_init_creates_user_md(tmp_path):
    MemoryScribe(workspace_root=tmp_path, session_id="test_session")
    user = tmp_path / ".citrine" / "memory" / "USER.md"
    assert user.exists()
    assert "User Profile" in user.read_text(encoding="utf-8")


def test_init_does_not_overwrite_existing_index(tmp_path):
    index = tmp_path / ".citrine" / "memory"
    index.mkdir(parents=True)
    (index / "INDEX.md").write_text("# Custom Index", encoding="utf-8")
    MemoryScribe(workspace_root=tmp_path, session_id="test_session")
    assert (index / "INDEX.md").read_text(encoding="utf-8") == "# Custom Index"


# ---------------------------------------------------------------------------
# write_turn
# ---------------------------------------------------------------------------

def test_write_turn_creates_markdown_file(scribe, tmp_path):
    scribe.write_turn("sess1", "Do something")
    time.sleep(0.05)
    session_files = list((tmp_path / ".citrine" / "memory" / "sessions" / "test_session" / "turns").glob("*.md"))
    assert len(session_files) == 1


def test_write_turn_contains_turn_id(scribe, tmp_path):
    scribe.write_turn("abc-123", "Goal")
    time.sleep(0.05)
    session_file = next((tmp_path / ".citrine" / "memory" / "sessions" / "test_session" / "turns").glob("*.md"))
    content = session_file.read_text(encoding="utf-8")
    assert "abc-123" in content


def test_write_turn_with_chat_history(scribe, tmp_path):
    history = [
        {"role": "user", "content": "Hello!", "raw_content": "Hello!", "turn": 1, "timestamp": "2024-01-01"},
        {"role": "assistant", "content": "Hi there!", "raw_content": "Hi there!", "turn": 1, "timestamp": "2024-01-01"},
    ]
    scribe.write_turn("s3", "hi", chat_history=history)
    time.sleep(0.05)
    session_file = next((tmp_path / ".citrine" / "memory" / "sessions" / "test_session" / "turns").glob("*.md"))
    content = session_file.read_text(encoding="utf-8")
    assert "Hello!" in content
    assert "Hi there!" in content


def test_write_turn_skips_system_messages(scribe, tmp_path):
    history = [
        {"role": "system", "content": "SYSTEM PROMPT", "turn": 0},
        {"role": "user", "content": "User says hi", "turn": 1},
    ]
    scribe.write_turn("s4", "hi", chat_history=history)
    time.sleep(0.05)
    session_file = next((tmp_path / ".citrine" / "memory" / "sessions" / "test_session" / "turns").glob("*.md"))
    content = session_file.read_text(encoding="utf-8")
    assert "SYSTEM PROMPT" not in content
    assert "User says hi" in content


# ---------------------------------------------------------------------------
# _format_chat_history — tool output truncation
# ---------------------------------------------------------------------------

def test_format_chat_history_truncates_long_tool_output(scribe):
    long_output = "X" * 600
    history = [
        {"role": "tool", "content": long_output, "name": "read_file"},
    ]
    result = scribe._format_chat_history(history)
    assert "truncated" in result
    assert long_output not in result  # full content must not appear


def test_format_chat_history_does_not_truncate_short_tool_output(scribe):
    short_output = "short result"
    history = [
        {"role": "tool", "content": short_output, "name": "read_file"},
    ]
    result = scribe._format_chat_history(history)
    assert short_output in result




# ---------------------------------------------------------------------------
# write_artifact
# ---------------------------------------------------------------------------

def test_write_artifact_creates_file(scribe, tmp_path):
    output_folder = str(tmp_path / "output")
    os.makedirs(output_folder, exist_ok=True)
    path = scribe.write_artifact("result.txt", "artifact content", output_folder)
    time.sleep(0.05)
    assert Path(path).exists()
    assert Path(path).read_text(encoding="utf-8") == "artifact content"


def test_write_artifact_returns_full_path(scribe, tmp_path):
    output_folder = str(tmp_path / "output")
    os.makedirs(output_folder, exist_ok=True)
    returned = scribe.write_artifact("out.md", "content", output_folder)
    time.sleep(0.05)
    assert "out.md" in returned


if __name__ == "__main__":
    pytest.main(["-v", __file__])
