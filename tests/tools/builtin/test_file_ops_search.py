# Citrine
# tests/tools/builtin/test_file_ops_search.py
# Purpose: Unit tests for atomic read_file (slicing, line numbering) and write_file.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.file_ops import read_file, write_file


def _make_executor(tmp_path):
    executor = MagicMock()
    executor.workspace_root = tmp_path

    def _resolve(p):
        path_obj = (tmp_path / p).resolve()
        if not path_obj.exists():
            raise FileNotFoundError(f"File not found: {p}")
        return path_obj

    def _resolve_path(p):
        return (tmp_path / p).resolve()

    executor.resolve_file.side_effect = _resolve
    executor._resolve_path.side_effect = _resolve_path
    executor.resolve_for_write.side_effect = _resolve_path
    return executor


@pytest.mark.asyncio
async def test_read_file_full(tmp_path):
    """Test reading full file prepends line numbers and header."""
    executor = _make_executor(tmp_path)
    (tmp_path / "sample.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await read_file(path="sample.py")

    assert "--- sample.py (Lines 1-3 of 3) ---" in result
    assert "   1 | a = 1" in result
    assert "   2 | b = 2" in result
    assert "   3 | c = 3" in result


@pytest.mark.asyncio
async def test_read_file_slice_lines(tmp_path):
    """Test reading specific line range with start_line and end_line."""
    executor = _make_executor(tmp_path)
    lines = [f"line {i}" for i in range(1, 21)]
    (tmp_path / "long.txt").write_text("\n".join(lines), encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await read_file(path="long.txt", start_line=5, end_line=8)

    assert "--- long.txt (Lines 5-8 of 20) ---" in result
    assert "   5 | line 5" in result
    assert "   8 | line 8" in result
    assert "line 4" not in result
    assert "line 9" not in result


@pytest.mark.asyncio
async def test_read_file_invalid_range(tmp_path):
    """Test reading invalid range returns an error."""
    executor = _make_executor(tmp_path)
    (tmp_path / "short.txt").write_text("single line\n", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await read_file(path="short.txt", start_line=10, end_line=15)

    assert "[ERROR]" in result
    assert "invalid or empty" in result


@pytest.mark.asyncio
async def test_read_file_system_prompt_blocked(tmp_path):
    """Test reading an injected system prompt file returns a notice."""
    executor = _make_executor(tmp_path)
    (tmp_path / "identity.md").write_text("System persona", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await read_file(path="identity.md")

    assert "[SYSTEM NOTICE]" in result
    assert "already injected" in result


@pytest.mark.asyncio
async def test_write_file_creates_subdirs(tmp_path):
    """Test write_file automatically creates parent directories."""
    executor = _make_executor(tmp_path)
    deep_path = "sub/nested/dir/output.txt"

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(path=deep_path, content="nested content")

    assert "SUCCESS" in result
    assert (tmp_path / "sub/nested/dir/output.txt").read_text() == "nested content"


@pytest.mark.asyncio
async def test_read_file_truncation_informative_stub(tmp_path):
    """Test that truncating a large file in read_file produces an informative stub with line numbers and tool call hints."""
    from src.utils.llm_utils import truncate_lines_middle

    # 1. Direct unit test of truncate_lines_middle with start_line and path
    lines = [f"{i:4d} | Line content {i}\n" for i in range(1, 201)]
    truncated = truncate_lines_middle(lines, max_chars=500, start_line=1, path="src/example.py")
    assert "<system_notice>" in truncated
    assert "</system_notice>" in truncated
    assert "LINES TRUNCATED: Lines" in truncated
    assert "To read the middle, call read_file with path='src/example.py', start_line=" in truncated

    # 2. Test via read_file with small mocked budget
    executor = _make_executor(tmp_path)
    file_content = "\n".join([f"line content number {i}" for i in range(1, 301)])
    (tmp_path / "big_file.py").write_text(file_content, encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor), \
         patch("src.tools.builtin.file_ops.citrine_config.get", return_value=500):
        result = await read_file(path="big_file.py")

    assert "<system_notice>" in result
    assert "</system_notice>" in result
    assert "LINES TRUNCATED: Lines" in result
    assert "To read the middle, call read_file with path='big_file.py', start_line=" in result


@pytest.mark.asyncio
async def test_write_file_auto_rebuilds_memory_index(tmp_path):
    """Writing a concept file to .citrine/memory/domain/ must trigger MEMORY.md index rebuild."""
    executor = _make_executor(tmp_path)
    concept_content = """---
type: Architecture
title: Event Bridge Pattern
description: Details of the WebSocket UI event bridge.
tags: [architecture, web]
---
# Content
"""
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(
            path=".citrine/memory/domain/bridge.md",
            content=concept_content,
        )

    assert "SUCCESS" in result
    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    content = memory_md.read_text(encoding="utf-8")
    assert "Event Bridge Pattern" in content
    assert "`[Architecture]`" in content
    assert "`tags: [architecture, web]`" in content


@pytest.mark.asyncio
async def test_grep_accepts_workspace_prefixed_directory_path(tmp_path):
    """grep must resolve workspace-prefixed directory paths via WorkspaceContext._resolve_path."""
    from src.tools.builtin.file_ops import grep
    from src.tools.workspace_context import WorkspaceContext

    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "module.py").write_text("UNIQUE_GREP_TOKEN = 42\n", encoding="utf-8")
    ctx = WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)

    with patch("src.tools.builtin.file_ops.get_executor", return_value=ctx):
        res = await grep(pattern="UNIQUE_GREP_TOKEN", path=f"{tmp_path.name}/pkg")

    assert "UNIQUE_GREP_TOKEN" in res
    assert "pkg/module.py" in res


