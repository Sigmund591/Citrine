# Citrine
# tests/tools/builtin/test_symlink_security.py
# Purpose: Empirical security tests verifying symlink path traversal and read-only protections.

from pathlib import Path

import pytest

from src.core.workspace import WorkspaceManager
from src.intelligence import ASTManager
from src.tools.builtin.file_ops import (
    READ_ONLY_ERROR,
    grep,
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

    # 3. write_file edit should also block edits
    edit_res = await write_file("fake_name.txt", target="ORIGINAL", content="HACKED")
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

    # write_file edit blocked
    edit_res = await write_file("fake_notes.txt", target="RULEBOOK", content="BYPASS")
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


@pytest.mark.asyncio
async def test_symlink_pointing_outside_workspace_grep_and_ast_denied(workspace: Path, tmp_path: Path):
    outside_py = tmp_path / "outside_secret.py"
    outside_py.write_text("def TOP_SECRET_EXTERNAL():\n    return 's3cr3t_val'\n", encoding="utf-8")

    outside_dir = tmp_path / "outside_pkg"
    outside_dir.mkdir()
    (outside_dir / "mod.py").write_text("class LeakedExternalClass:\n    pass\n", encoding="utf-8")

    (workspace / "innocent_link.py").symlink_to(outside_py)
    (workspace / "escaped_pkg").symlink_to(outside_dir)

    (workspace / "identity.md").write_text("SECRET_SYSTEM_IDENTITY", encoding="utf-8")
    (workspace / "alias_prompt.txt").symlink_to(workspace / "identity.md")

    session_dir = workspace / ".citrine" / "sessions" / "s1"
    session_dir.mkdir(parents=True)
    (session_dir / "turn.md").write_text("PAST_SESSION_SECRET", encoding="utf-8")
    (workspace / "session_link.md").symlink_to(session_dir / "turn.md")

    grep_external = await grep(pattern="TOP_SECRET_EXTERNAL", path=".")
    assert "(0 matches)" in grep_external
    assert "s3cr3t_val" not in grep_external

    grep_dir = await grep(pattern="LeakedExternalClass", path=".")
    assert "(0 matches)" in grep_dir

    grep_prompt = await grep(pattern="SECRET_SYSTEM_IDENTITY", path=".")
    assert "(0 matches)" in grep_prompt

    grep_session = await grep(pattern="PAST_SESSION_SECRET", path=".")
    assert "(0 matches)" in grep_session

    ast_mgr = ASTManager(workspace)
    assert "TOP_SECRET_EXTERNAL" not in ast_mgr.get_project_outline()
    refs = ast_mgr.find_function_references("TOP_SECRET_EXTERNAL")
    assert "No references found" in refs and "innocent_link.py" not in refs

    WorkspaceManager(workspace, workspace).generate_local_index()
    assert "mod.py" not in (workspace / ".citrine" / "FILE_TREE.md").read_text(encoding="utf-8")
