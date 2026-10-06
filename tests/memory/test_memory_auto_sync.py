# Citrine
# tests/memory/test_memory_auto_sync.py
# Purpose: Regression and contract tests for MemoryScribe memory synchronization,
#          index rebuilding, Git versioning, and file_ops decoupling.

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.memory.memory_scribe import MemoryScribe
from src.tools.builtin.file_ops import (
    EditOperation,
    multi_edit,
    preview_file_operation,
    write_file,
)
from src.tools.workspace_context import WorkspaceContext


def _setup_workspace(tmp_path: Path) -> WorkspaceContext:
    (tmp_path / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    return WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)


@pytest.mark.asyncio
async def test_sync_memory_file_rebuilds_index_for_memory_doc(tmp_path: Path):
    """Writing a memory document in domain/ rebuilds MEMORY.md."""
    _setup_workspace(tmp_path)
    mem_dir = tmp_path / ".citrine" / "memory" / "domain"
    mem_dir.mkdir(parents=True)
    doc_path = mem_dir / "database_schema.md"
    doc_path.write_text(
        "---\ntype: Architecture\ntitle: DB Schema\ndescription: Core Postgres tables.\n---\n# DB\n",
        encoding="utf-8",
    )

    synced = await MemoryScribe.sync_memory_file(tmp_path, doc_path, action="write")
    assert synced is True

    index_file = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert index_file.exists()
    content = index_file.read_text(encoding="utf-8")
    assert "database_schema.md" in content
    assert "DB Schema" in content
    assert "`[Architecture]`" in content


@pytest.mark.asyncio
async def test_sync_memory_file_ignores_non_memory_paths(tmp_path: Path):
    """Files outside .citrine/memory/ must return False without indexing."""
    _setup_workspace(tmp_path)
    outside_file = tmp_path / "src" / "main.py"
    outside_file.parent.mkdir(parents=True)
    outside_file.write_text("print('hello')", encoding="utf-8")

    synced = await MemoryScribe.sync_memory_file(tmp_path, outside_file, action="write")
    assert synced is False

    index_file = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert not index_file.exists()


@pytest.mark.asyncio
async def test_sync_memory_file_ignores_sessions_turns_and_memory_md(tmp_path: Path):
    """Excluded subdirectories (sessions, turns) and MEMORY.md itself must be skipped."""
    _setup_workspace(tmp_path)
    mem_dir = tmp_path / ".citrine" / "memory"
    mem_dir.mkdir(parents=True)

    turns_doc = mem_dir / "turns" / "turn_1.md"
    turns_doc.parent.mkdir(parents=True)
    turns_doc.write_text("turn data", encoding="utf-8")

    memory_md = mem_dir / "MEMORY.md"
    memory_md.write_text("# Existing index", encoding="utf-8")

    assert await MemoryScribe.sync_memory_file(tmp_path, turns_doc, "write") is False
    assert await MemoryScribe.sync_memory_file(tmp_path, memory_md, "write") is False


@pytest.mark.asyncio
async def test_sync_memory_file_git_versioning_enabled(tmp_path: Path):
    """When memory.git_versioning is True, git add and commit are invoked."""
    _setup_workspace(tmp_path)
    mem_dir = tmp_path / ".citrine" / "memory" / "domain"
    mem_dir.mkdir(parents=True)
    doc_path = mem_dir / "guide.md"
    doc_path.write_text("---\ntitle: Guide\n---\n# Guide\n", encoding="utf-8")

    mock_run = MagicMock()
    with patch("src.core.config.get", side_effect=lambda k, default=None: True if k == "memory.git_versioning" else default), \
         patch("subprocess.run", mock_run):
        synced = await MemoryScribe.sync_memory_file(tmp_path, doc_path, action="write")

    assert synced is True
    assert mock_run.call_count == 2
    # Verify git add .
    first_call_args = mock_run.call_args_list[0][0][0]
    assert first_call_args == ["git", "add", "."]
    # Verify git commit
    second_call_args = mock_run.call_args_list[1][0][0]
    assert second_call_args[:3] == ["git", "commit", "-m"]
    assert "Auto-memory: write domain/guide.md" in second_call_args[3]


@pytest.mark.asyncio
async def test_sync_memory_file_real_git_commit(tmp_path: Path):
    """Live Git integration: verify git add and commit actually record changes in a real Git repo."""
    _setup_workspace(tmp_path)
    mem_dir = tmp_path / ".citrine" / "memory"
    mem_dir.mkdir(parents=True)

    # Initialize a real Git repository in .citrine/memory
    subprocess.run(["git", "init"], cwd=mem_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Citrine Test"], cwd=mem_dir, check=True)
    subprocess.run(["git", "config", "user.email", "test@citrine.local"], cwd=mem_dir, check=True)

    # Seed an initial commit so HEAD exists
    init_file = mem_dir / "init.txt"
    init_file.write_text("seed", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=mem_dir, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=mem_dir, check=True)

    # Now create a memory document and trigger sync_memory_file with git_versioning enabled
    doc_path = mem_dir / "domain" / "architecture.md"
    doc_path.parent.mkdir(parents=True)
    doc_path.write_text("---\ntitle: Architecture\n---\n# Arch\n", encoding="utf-8")

    with patch("src.core.config.get", side_effect=lambda k, default=None: True if k == "memory.git_versioning" else default):
        synced = await MemoryScribe.sync_memory_file(tmp_path, doc_path, action="write")

    assert synced is True

    # Inspect the real git log to verify the commit actually exists
    log_res = subprocess.run(
        ["git", "log", "-n", "1", "--format=%s"],
        cwd=mem_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    assert log_res.stdout.strip() == "Auto-memory: write domain/architecture.md"



@pytest.mark.asyncio
async def test_sync_memory_file_git_failure_handled_gracefully(tmp_path: Path):
    """Git execution failures must be logged and handled without raising."""
    _setup_workspace(tmp_path)
    mem_dir = tmp_path / ".citrine" / "memory" / "domain"
    mem_dir.mkdir(parents=True)
    doc_path = mem_dir / "guide.md"
    doc_path.write_text("---\ntitle: Guide\n---\n# Guide\n", encoding="utf-8")

    def _raise_git(*args, **kwargs):
        raise OSError("git not found")

    with patch("src.core.config.get", side_effect=lambda k, default=None: True if k == "memory.git_versioning" else default), \
         patch("subprocess.run", side_effect=_raise_git):
        synced = await MemoryScribe.sync_memory_file(tmp_path, doc_path, action="write")

    # Should still succeed in indexing and return True without throwing
    assert synced is True
    index_file = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert index_file.exists()


@pytest.mark.asyncio
async def test_file_ops_write_file_delegates_to_memory_scribe(tmp_path: Path):
    """write_file triggers memory sync through MemoryScribe when modifying memory docs."""
    executor = _setup_workspace(tmp_path)
    doc_rel = ".citrine/memory/domain/service_spec.md"
    content = "---\ntype: Service\ntitle: Auth Service\n---\n# Auth\n"

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor), \
         patch.object(MemoryScribe, "sync_memory_file", wraps=MemoryScribe.sync_memory_file) as mock_sync:
        res = await write_file(path=doc_rel, content=content)

    assert "[SYSTEM SUCCESS" in res
    assert mock_sync.call_count == 1
    call_args = mock_sync.call_args[0]
    assert call_args[0] == tmp_path
    assert call_args[1].name == "service_spec.md"
    assert call_args[2] == "write"

    # Index was updated
    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    assert "Auth Service" in memory_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_file_ops_multi_edit_delegates_to_memory_scribe(tmp_path: Path):
    """multi_edit triggers memory sync through MemoryScribe when modifying memory docs."""
    executor = _setup_workspace(tmp_path)
    doc_rel = ".citrine/memory/domain/service_spec.md"
    full_path = tmp_path / doc_rel
    full_path.parent.mkdir(parents=True)
    full_path.write_text("---\ntitle: Auth V1\n---\n# Auth\n", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor), \
         patch.object(MemoryScribe, "sync_memory_file", wraps=MemoryScribe.sync_memory_file) as mock_sync:
        res = await multi_edit(
            path=doc_rel,
            edits=[EditOperation(old_str="Auth V1", new_str="Auth V2")],
        )

    assert "[SYSTEM SUCCESS]" in res
    assert mock_sync.call_count == 1
    assert mock_sync.call_args[0][2] == "multi_edit"

    memory_md = tmp_path / ".citrine" / "memory" / "MEMORY.md"
    assert memory_md.exists()
    assert "Auth V2" in memory_md.read_text(encoding="utf-8")


def test_file_ops_has_no_subprocess_coupling():
    """file_ops.py must not import subprocess or run_async_subprocess."""
    import src.tools.builtin.file_ops as file_ops_module

    assert not hasattr(file_ops_module, "subprocess")
    assert not hasattr(file_ops_module, "run_async_subprocess")


@pytest.mark.asyncio
async def test_multi_edit_and_preview_consistent_validation(tmp_path: Path):
    """Validation errors must be identical between multi_edit and preview_file_operation."""
    executor = _setup_workspace(tmp_path)
    file_path = tmp_path / "sample.py"
    file_path.write_text("x = 1\nx = 1\n", encoding="utf-8")

    # 1. Ambiguous match error parity
    ambiguous_edits = [{"old_str": "x = 1", "new_str": "x = 2"}]
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        _, preview_err = preview_file_operation("multi_edit", {"path": "sample.py", "edits": ambiguous_edits})
        exec_err = await multi_edit(
            path="sample.py",
            edits=[EditOperation(old_str="x = 1", new_str="x = 2")],
        )

    assert preview_err == exec_err
    assert preview_err is not None
    assert "Ambiguous match" in preview_err

    # 2. Missing old_str error parity
    missing_edits = [{"old_str": "not_there", "new_str": "replaced"}]
    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        _, preview_err2 = preview_file_operation("multi_edit", {"path": "sample.py", "edits": missing_edits})
        exec_err2 = await multi_edit(
            path="sample.py",
            edits=[EditOperation(old_str="not_there", new_str="replaced")],
        )

    assert preview_err2 == exec_err2
    assert preview_err2 is not None
    assert "Could not find `old_str`" in preview_err2
