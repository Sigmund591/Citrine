# Citrine
# tests/tools/builtin/test_symlink_security.py
# Purpose: Empirical security tests verifying symlink path traversal and read-only protections.

from pathlib import Path

import pytest

from src.tools.builtin.file_ops import (
    READ_ONLY_ERROR,
    multi_edit,
    preview_file_operation,
    read_file,
    write_file,
)
from src.tools.workspace_context import WorkspaceContext


@pytest.fixture
def workspace(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    install = tmp_path / "install"
    install.mkdir()
    _ = WorkspaceContext(ws, install)
    return ws


@pytest.mark.asyncio
async def test_symlink_pointing_outside_workspace_read_denied(workspace: Path, tmp_path: Path):
    secret_outside = tmp_path / "outside_secret.txt"
    secret_outside.write_text("SUPER_SECRET_TOKEN", encoding="utf-8")

    link = workspace / "link_to_outside"
    link.symlink_to(secret_outside)

    result = await read_file("link_to_outside")
    assert "Path traversal denied" in result
    assert "SUPER_SECRET_TOKEN" not in result


@pytest.mark.asyncio
async def test_symlink_pointing_outside_workspace_write_denied(workspace: Path, tmp_path: Path):
    outside_target = tmp_path / "outside_target.txt"
    outside_target.write_text("ORIGINAL", encoding="utf-8")

    link = workspace / "link_outside_write"
    link.symlink_to(outside_target)

    result = await write_file("link_outside_write", "OVERWRITTEN")
    assert "Path traversal denied" in result
    assert outside_target.read_text(encoding="utf-8") == "ORIGINAL"


@pytest.mark.asyncio
async def test_symlink_directory_escape_denied(workspace: Path, tmp_path: Path):
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    secret = outside_dir / "secret.txt"
    secret.write_text("SENSITIVE_DATA", encoding="utf-8")

    link_dir = workspace / "escape_dir"
    link_dir.symlink_to(outside_dir)

    result = await read_file("escape_dir/secret.txt")
    assert "Path traversal denied" in result
    assert "SENSITIVE_DATA" not in result


@pytest.mark.asyncio
async def test_symlink_to_identity_md_write_blocked(workspace: Path):
    identity = workspace / "identity.md"
    identity.write_text("ORIGINAL IDENTITY", encoding="utf-8")

    link = workspace / "fake_name.txt"
    link.symlink_to(identity)

    # 1. read_file should detect it resolves to an injected system prompt
    read_res = await read_file("fake_name.txt")
    assert "File content is already injected" in read_res

    # 2. write_file should block edits to resolved system prompt
    write_res = await write_file("fake_name.txt", "MALICIOUS PROMPT")
    assert "Manual edits aborted" in write_res
    assert identity.read_text(encoding="utf-8") == "ORIGINAL IDENTITY"

    # 3. multi_edit should also block edits
    edit_res = await multi_edit("fake_name.txt", [{"old_str": "ORIGINAL", "new_str": "HACKED"}])
    assert "Manual edits aborted" in edit_res
    assert identity.read_text(encoding="utf-8") == "ORIGINAL IDENTITY"

    # 4. preview_file_operation should refuse preview
    diff, err = preview_file_operation("write_file", {"path": "fake_name.txt", "content": "NEW"})
    assert diff is None
    assert err is not None
    assert "Manual edits aborted" in err


@pytest.mark.asyncio
async def test_symlink_to_agents_md_write_blocked(workspace: Path):
    agents = workspace / "AGENTS.md"
    agents.write_text("RULEBOOK", encoding="utf-8")

    link = workspace / "fake_notes.txt"
    link.symlink_to(agents)

    # write_file blocked by read-only guard on resolved path
    write_res = await write_file("fake_notes.txt", "TAMPERED RULES")
    assert write_res == READ_ONLY_ERROR
    assert agents.read_text(encoding="utf-8") == "RULEBOOK"

    # multi_edit blocked
    edit_res = await multi_edit("fake_notes.txt", [{"old_str": "RULEBOOK", "new_str": "BYPASS"}])
    assert edit_res == READ_ONLY_ERROR
    assert agents.read_text(encoding="utf-8") == "RULEBOOK"


@pytest.mark.asyncio
async def test_symlink_to_git_internals_write_blocked(workspace: Path):
    git_dir = workspace / ".git"
    git_dir.mkdir()
    config_file = git_dir / "config"
    config_file.write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")

    link = workspace / "harmless_link"
    link.symlink_to(config_file)

    write_res = await write_file("harmless_link", "EXPLOIT")
    assert write_res == READ_ONLY_ERROR
    assert "[core]" in config_file.read_text(encoding="utf-8")
