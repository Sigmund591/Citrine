# Citrine v0.3.0
# tests/tools/builtin/test_file_ops_readonly.py
# Purpose: AGENTS.md is readable for rule discovery but must never be writable.

import pytest
from src.tools.builtin.file_ops import file_system_op
from src.tools.tool_executor import ToolExecutor


@pytest.fixture(autouse=True)
def setup_executor(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Project Rules\nDo the thing.\n")
    return ToolExecutor(workspace_root=tmp_path, install_dir=tmp_path)


@pytest.mark.asyncio
async def test_agents_md_is_readable():
    result = await file_system_op(action="read", path="AGENTS.md")
    assert "Project Rules" in result
    assert "<error>" not in result.lower()


@pytest.mark.asyncio
async def test_agents_md_write_is_blocked():
    result = await file_system_op(action="write", path="AGENTS.md", content="hijacked")
    assert "read-only" in result
    # The file on disk must be unchanged.
    import src.tools.tool_executor as te
    content = (te.get_executor().workspace_root / "AGENTS.md").read_text()
    assert "hijacked" not in content
    assert "Project Rules" in content


@pytest.mark.asyncio
async def test_agents_md_edit_is_blocked():
    result = await file_system_op(
        action="edit", path="AGENTS.md", old_str="Do the thing.", new_str="Do nothing."
    )
    assert "read-only" in result


@pytest.mark.asyncio
async def test_other_files_are_still_writable(tmp_path):
    result = await file_system_op(action="write", path="notes.md", content="hello")
    assert "SUCCESS" in result
    assert (tmp_path / "notes.md").read_text() == "hello"


@pytest.mark.asyncio
async def test_memory_domain_write_updates_memory_md(tmp_path):
    domain_path = ".citrine/memory/domain/test_doc.md"
    content = """---
type: Guideline
title: Test Document
description: A document testing live memory indexing.
---
# Test Document
Content
"""
    result = await file_system_op(action="write", path=domain_path, content=content)
    assert "SUCCESS" in result

    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    index_text = memory_md.read_text(encoding="utf-8")
    assert "test_doc.md" in index_text
    assert "Test Document" in index_text
    assert "`[Guideline]`" in index_text

