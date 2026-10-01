# Citrine v0.5.0
# tests/tools/builtin/test_grep.py
# Purpose: Unit tests for the grep tool.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.file_ops import grep


def _make_executor(tmp_path):
    executor = MagicMock()
    executor.workspace_root = tmp_path

    def _resolve(p):
        path_obj = (tmp_path / p).resolve()
        if not path_obj.exists():
            raise FileNotFoundError(f"File not found: {p}")
        return path_obj

    executor.resolve_file.side_effect = _resolve
    return executor


@pytest.mark.asyncio
async def test_grep_substring_with_context(tmp_path):
    """Test substring grep with surrounding context lines."""
    executor = _make_executor(tmp_path)
    file1 = tmp_path / "hello.py"
    file1.write_text(
        "line 1\nline 2\ntarget line\nline 4\nline 5\n",
        encoding="utf-8",
    )

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern="target line", path=".", context_lines=2)

    assert "hello.py" in result
    assert ">    3 | target line" in result
    assert "     1 | line 1" in result
    assert "     2 | line 2" in result
    assert "     4 | line 4" in result
    assert "     5 | line 5" in result


@pytest.mark.asyncio
async def test_grep_regex(tmp_path):
    """Test regex grep."""
    executor = _make_executor(tmp_path)
    file1 = tmp_path / "calc.py"
    file1.write_text(
        "x = 10\ny = 20\nresult_sum = x + y\nresult_mult = x * y\n",
        encoding="utf-8",
    )

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern=r"result_\w+", path=".", is_regex=True, context_lines=0)

    assert ">    3 | result_sum = x + y" in result
    assert ">    4 | result_mult = x * y" in result
    assert "x = 10" not in result


@pytest.mark.asyncio
async def test_grep_single_file(tmp_path):
    """Test grepping a specific single file."""
    executor = _make_executor(tmp_path)
    fpath = tmp_path / "single.txt"
    fpath.write_text("alpha\nbravo\ncharlie\n", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern="bravo", path="single.txt", context_lines=1)

    assert "single.txt" in result
    assert ">    2 | bravo" in result
    assert "     1 | alpha" in result
    assert "     3 | charlie" in result


@pytest.mark.asyncio
async def test_grep_no_matches(tmp_path):
    """Test grepping when pattern is not found."""
    executor = _make_executor(tmp_path)
    (tmp_path / "f.txt").write_text("nothing here", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern="nonexistent_pattern", path=".")

    assert "No matches found" in result


@pytest.mark.asyncio
async def test_grep_invalid_regex(tmp_path):
    """Test that invalid regex returns a descriptive error without crashing."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern="[invalid(regex", path=".", is_regex=True)

    assert "[ERROR]" in result
    assert "Invalid regular expression" in result


@pytest.mark.asyncio
async def test_grep_nonexistent_path(tmp_path):
    """Test grepping a nonexistent directory/file."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await grep(pattern="foo", path="missing_dir")

    assert "[ERROR]" in result
    assert "does not exist" in result


@pytest.mark.asyncio
async def test_grep_blocks_sessions_and_logs_directory(tmp_path):
    """Direct search of .citrine/sessions or .citrine/logs must be blocked to prevent token flooding."""
    executor = _make_executor(tmp_path)
    sessions_dir = tmp_path / ".citrine" / "sessions" / "20260920_000000"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    (sessions_dir / "turn.md").write_text("historical conversation", encoding="utf-8")

    logs_dir = tmp_path / ".citrine" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "debug.log").write_text("verbose logs", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result_sessions = await grep(pattern=".*", path=".citrine/sessions", is_regex=True)
        result_logs = await grep(pattern=".*", path=".citrine/logs", is_regex=True)

    assert "[ERROR]" in result_sessions
    assert "blocked to prevent context token flooding" in result_sessions
    assert "session-recall" in result_sessions

    assert "[ERROR]" in result_logs
    assert "blocked to prevent context token flooding" in result_logs
