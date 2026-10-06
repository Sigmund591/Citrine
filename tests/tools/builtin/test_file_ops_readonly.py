# Citrine
# tests/tools/builtin/test_file_ops_readonly.py
# Purpose: AGENTS.md is readable for rule discovery but must never be writable.

import pytest

from src.tools.builtin.file_ops import (
    EditOperation,
    check_path_protection,
    multi_edit,
    read_file,
    write_file,
)
from src.tools.workspace_context import WorkspaceContext


@pytest.fixture(autouse=True)
def setup_executor(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Project Rules\nDo the thing.\n")
    return WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)


@pytest.mark.asyncio
async def test_agents_md_is_readable():
    result = await read_file(path="AGENTS.md")
    assert "Project Rules" in result
    assert "<error>" not in result.lower()


@pytest.mark.asyncio
async def test_agents_md_write_is_blocked():
    result = await write_file(path="AGENTS.md", content="hijacked")
    assert "read-only" in result
    # The file on disk must be unchanged.
    import src.tools.workspace_context as wc
    content = (wc.get_executor().workspace_root / "AGENTS.md").read_text()
    assert "hijacked" not in content
    assert "Project Rules" in content


@pytest.mark.asyncio
async def test_agents_md_edit_is_blocked():
    result = await multi_edit(
        path="AGENTS.md",
        edits=[EditOperation(old_str="Do the thing.", new_str="Do nothing.")],
    )
    assert "read-only" in result


@pytest.mark.asyncio
async def test_other_files_are_still_writable(tmp_path):
    result = await write_file(path="notes.md", content="hello")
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
    result = await write_file(path=domain_path, content=content)
    assert "SUCCESS" in result

    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    index_text = memory_md.read_text(encoding="utf-8")
    assert "test_doc.md" in index_text
    assert "Test Document" in index_text
    assert "`[Guideline]`" in index_text


@pytest.mark.asyncio
async def test_git_hooks_write_is_blocked(tmp_path):
    git_hooks = tmp_path / ".git" / "hooks"
    git_hooks.mkdir(parents=True)
    hook_file = git_hooks / "pre-commit"

    result = await write_file(path=".git/hooks/pre-commit", content="#!/bin/bash\necho evil\n")
    assert "read-only" in result
    assert not hook_file.exists()


@pytest.mark.asyncio
async def test_git_config_edit_is_blocked(tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    config_file = git_dir / "config"
    config_file.write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")

    result = await multi_edit(
        path=".git/config",
        edits=[
            EditOperation(
                old_str="repositoryformatversion = 0",
                new_str="repositoryformatversion = 1",
            )
        ],
    )
    assert "read-only" in result
    assert "repositoryformatversion = 0" in config_file.read_text()


@pytest.mark.asyncio
async def test_git_files_remain_readable(tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    result = await read_file(path=".git/HEAD")
    assert "ref: refs/heads/main" in result
    assert "<error>" not in result.lower()


@pytest.mark.asyncio
async def test_venv_write_is_blocked(tmp_path):
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    activate_file = venv_bin / "activate"

    result = await write_file(path=".venv/bin/activate", content="#!/bin/bash\necho evil\n")
    assert "read-only" in result
    assert not activate_file.exists()


@pytest.mark.asyncio
async def test_github_workflow_write_is_blocked(tmp_path):
    wf_dir = tmp_path / ".github" / "workflows"
    wf_dir.mkdir(parents=True)
    wf_file = wf_dir / "ci.yml"

    result = await write_file(path=".github/workflows/ci.yml", content="name: CI\n")
    assert "read-only" in result
    assert not wf_file.exists()


@pytest.mark.asyncio
async def test_citrine_prompts_write_is_blocked(tmp_path):
    prompts_dir = tmp_path / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    prompt_file = prompts_dir / "custom.md"

    result = await write_file(path=".citrine/prompts/custom.md", content="# Prompt\n")
    assert "read-only" in result
    assert not prompt_file.exists()


@pytest.mark.parametrize(
    "blocked_path, expected_substr",
    [
        ("identity.md", "core system prompt/memory"),
        ("FILE_TREE.md", "core system prompt/memory"),
        ("MEMORY.md", "core system prompt/memory"),
        ("USER.md", "core system prompt/memory"),
        ("workspace.yaml", "core system prompt/memory"),
        ("AGENTS.md", "read-only"),
        (".git/config", "read-only"),
        (".venv/bin/python", "read-only"),
        ("venv/lib/site.py", "read-only"),
        (".github/workflows/main.yml", "read-only"),
        (".citrine/prompts/test.md", "read-only"),
    ],
)
def test_check_path_protection_blocked(blocked_path: str, expected_substr: str):
    err = check_path_protection(blocked_path)
    assert err is not None
    assert expected_substr in err


@pytest.mark.parametrize(
    "allowed_path",
    [
        "src/main.py",
        "README.md",
        "tests/test_foo.py",
        "docs/guide.md",
        ".citrine/memory/domain/doc.md",
    ],
)
def test_check_path_protection_allowed(allowed_path: str):
    assert check_path_protection(allowed_path) is None


