# Citrine v0.2.0
# tests/tools/builtin/test_file_ops_search.py
# Purpose: Unit tests for the search action in file_system_op.

import pytest
from unittest.mock import patch, MagicMock
from src.tools.builtin.file_ops import file_system_op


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
async def test_search_filename_glob(tmp_path):
    """Test searching files by filename glob pattern."""
    executor = _make_executor(tmp_path)

    # Create dummy files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "src" / "utils.py").write_text("def util(): pass", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Test Docs", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await file_system_op(
            action="search",
            path=".",
            pattern="*.py",
            search_type="filename",
        )

    assert "main.py" in result
    assert "utils.py" in result
    assert "README.md" not in result


@pytest.mark.asyncio
async def test_search_content_regex(tmp_path):
    """Test searching file content by regex/keyword pattern."""
    executor = _make_executor(tmp_path)

    (tmp_path / "file1.txt").write_text("alpha\nbeta\ngamma", encoding="utf-8")
    (tmp_path / "file2.txt").write_text("delta\nbeta_special\nepsilon", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await file_system_op(
            action="search",
            path=".",
            pattern="beta",
            search_type="content",
        )

    assert "file1.txt:2: beta" in result
    assert "file2.txt:2: beta_special" in result
    assert "alpha" not in result


@pytest.mark.asyncio
async def test_search_content_missing_pattern(tmp_path):
    """Test that content search fails gracefully when pattern is omitted."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await file_system_op(
            action="search",
            path=".",
            search_type="content",
        )
    assert "[ERROR]" in result
    assert "'pattern' is required" in result


@pytest.mark.asyncio
async def test_search_nonexistent_path(tmp_path):
    """Test searching in a non-existent path."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await file_system_op(
            action="search",
            path="non_existent_folder",
            pattern="*.py",
            search_type="filename",
        )
    assert "[ERROR]" in result
    assert "does not exist" in result


@pytest.mark.asyncio
async def test_search_content_invalid_regex_fallback(tmp_path):
    """Test that invalid regex patterns like **/*.py do not crash content search."""
    executor = _make_executor(tmp_path)
    (tmp_path / "test.py").write_text("import **/*.py here", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await file_system_op(
            action="search",
            path=".",
            pattern="**/*.py",
            search_type="content",
        )

    assert "test.py:1: import **/*.py here" in result
    assert "[ERROR]" not in result
