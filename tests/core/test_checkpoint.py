# Citrine
# tests/core/test_checkpoint.py
# Purpose: Unit tests for Git-backed WorkspaceCheckpointManager.

import json
import os
import subprocess
from pathlib import Path

import pytest

from src.core.checkpoint import WorkspaceCheckpointManager


@pytest.fixture
def git_repo(tmp_path: Path):
    """Create a temporary git repository with initial commit and test files."""
    # Configure git author to avoid commit errors
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Citrine Test"
    env["GIT_AUTHOR_EMAIL"] = "test@citrine.local"
    env["GIT_COMMITTER_NAME"] = "Citrine Test"
    env["GIT_COMMITTER_EMAIL"] = "test@citrine.local"

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Citrine Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@citrine.local"], cwd=tmp_path, check=True)

    gitignore = tmp_path / ".gitignore"
    gitignore.write_text(".citrine/\n", encoding="utf-8")

    # Initial files
    f1 = tmp_path / "hello.txt"
    f1.write_text("Hello, world!", encoding="utf-8")

    f2 = tmp_path / "src" / "main.py"
    f2.parent.mkdir(parents=True, exist_ok=True)
    f2.write_text("def run():\n    return 42\n", encoding="utf-8")

    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=tmp_path, check=True, capture_output=True, env=env)

    return tmp_path


def test_create_checkpoint(git_repo: Path):
    mgr = WorkspaceCheckpointManager()
    session_id = "test_sess_01"

    sha = mgr.create_checkpoint(git_repo, session_id, turn=1)
    assert sha is not None
    assert len(sha) == 40

    chk_file = git_repo / ".citrine" / "sessions" / session_id / "checkpoints.json"
    assert chk_file.exists()
    data = json.loads(chk_file.read_text(encoding="utf-8"))
    assert data.get("1") == sha


def test_rollback_file_modifications(git_repo: Path):
    mgr = WorkspaceCheckpointManager()
    session_id = "test_sess_02"

    # Turn 1 checkpoint
    sha = mgr.create_checkpoint(git_repo, session_id, turn=1)
    assert sha is not None

    # Simulate agent modifying hello.txt
    f1 = git_repo / "hello.txt"
    f1.write_text("Modified by agent!", encoding="utf-8")

    # Simulate agent creating a new file in a new directory
    new_dir = git_repo / "generated" / "sub"
    new_dir.mkdir(parents=True, exist_ok=True)
    new_file = new_dir / "output.py"
    new_file.write_text("print('generated')\n", encoding="utf-8")

    # Simulate agent deleting src/main.py
    f2 = git_repo / "src" / "main.py"
    f2.unlink()

    assert f1.read_text() == "Modified by agent!"
    assert new_file.exists()
    assert not f2.exists()

    # Turn 2 checkpoint taken before turn 2
    mgr.create_checkpoint(git_repo, session_id, turn=2)

    # Rollback to turn 1
    reverted = mgr.rollback_to_checkpoint(git_repo, session_id, target_turn=1)

    assert "hello.txt" in reverted
    assert "generated/sub/output.py" in reverted
    assert "src/main.py" in reverted

    # Verify workspace state
    assert f1.read_text(encoding="utf-8") == "Hello, world!"
    assert not new_file.exists()
    assert not new_dir.exists()  # empty parent directories cleaned up
    assert f2.exists()
    assert f2.read_text(encoding="utf-8") == "def run():\n    return 42\n"

    # Verify git status is clean
    res = subprocess.run(["git", "status", "--porcelain"], cwd=git_repo, capture_output=True, text=True, check=True)
    assert res.stdout.strip() == ""

    # Verify checkpoint 2 was pruned and checkpoint 1 was also pruned (since target_turn=1)
    data = json.loads((git_repo / ".citrine" / "sessions" / session_id / "checkpoints.json").read_text(encoding="utf-8"))
    assert "1" not in data
    assert "2" not in data


def test_rollback_preserves_earlier_checkpoints(git_repo: Path):
    mgr = WorkspaceCheckpointManager()
    session_id = "test_sess_03"

    # Turn 1
    mgr.create_checkpoint(git_repo, session_id, turn=1)

    f1 = git_repo / "hello.txt"
    f1.write_text("Turn 1 edit", encoding="utf-8")

    # Turn 2
    mgr.create_checkpoint(git_repo, session_id, turn=2)

    f1.write_text("Turn 2 edit", encoding="utf-8")

    # Turn 3
    mgr.create_checkpoint(git_repo, session_id, turn=3)

    f1.write_text("Turn 3 edit", encoding="utf-8")

    # Rollback to turn 2
    mgr.rollback_to_checkpoint(git_repo, session_id, target_turn=2)

    assert f1.read_text(encoding="utf-8") == "Turn 1 edit"

    chk_file = git_repo / ".citrine" / "sessions" / session_id / "checkpoints.json"
    data = json.loads(chk_file.read_text(encoding="utf-8"))
    assert "1" in data
    assert "2" not in data
    assert "3" not in data


def test_non_git_directory(tmp_path: Path):
    mgr = WorkspaceCheckpointManager()
    sha = mgr.create_checkpoint(tmp_path, "session_no_git", turn=1)
    assert sha is None

    reverted = mgr.rollback_to_checkpoint(tmp_path, "session_no_git", target_turn=1)
    assert reverted == []


def test_rollback_preserves_citrine_internal_files_and_user_staging(git_repo: Path):
    mgr = WorkspaceCheckpointManager()
    session_id = "test_sess_protect"

    # User has staged a file manually
    user_file = git_repo / "user_staged.txt"
    user_file.write_text("User work in progress", encoding="utf-8")
    subprocess.run(["git", "add", "user_staged.txt"], cwd=git_repo, check=True)

    # Checkpoint taken before turn 1
    sha = mgr.create_checkpoint(git_repo, session_id, turn=1)
    assert sha is not None

    # Citrine internal files created during turn (e.g. session logs, memory)
    citrine_meta = git_repo / ".citrine" / "sessions" / session_id / "test_data.json"
    citrine_meta.parent.mkdir(parents=True, exist_ok=True)
    citrine_meta.write_text('{"turn": 1}', encoding="utf-8")

    # Agent creates workspace file
    agent_file = git_repo / "agent_code.py"
    agent_file.write_text("print('hello')", encoding="utf-8")

    # Rollback to turn 1
    reverted = mgr.rollback_to_checkpoint(git_repo, session_id, target_turn=1)

    # Agent file reverted, but .citrine internal files MUST NOT be in reverted
    assert "agent_code.py" in reverted
    assert not any(f.startswith(".citrine") for f in reverted)
    assert citrine_meta.exists()

    # User staged file is still staged
    st = subprocess.run(
        ["git", "status", "--porcelain"], cwd=git_repo, capture_output=True, text=True, check=True
    ).stdout
    assert "A  user_staged.txt" in st


def test_rollback_added_symlinks_do_not_delete_targets_and_typechange_restored(git_repo: Path):
    outside = git_repo.parent / "outside_keep.txt"
    outside.write_text("KEEP", encoding="utf-8")

    mgr = WorkspaceCheckpointManager()
    mgr.create_checkpoint(git_repo, "test_sess_symlink", turn=1)

    (git_repo / "alias_src").symlink_to(git_repo / "src")
    (git_repo / "alias_hello.txt").symlink_to(git_repo / "hello.txt")
    (git_repo / "link_outside").symlink_to(outside)

    main_py = git_repo / "src" / "main.py"
    main_py.unlink()
    main_py.symlink_to(git_repo / "hello.txt")

    mgr.rollback_to_checkpoint(git_repo, "test_sess_symlink", target_turn=1)

    assert (git_repo / "src").is_dir()
    assert not (git_repo / "src").is_symlink()
    assert main_py.is_file()
    assert not main_py.is_symlink()
    assert main_py.read_text(encoding="utf-8") == "def run():\n    return 42\n"
    assert (git_repo / "hello.txt").read_text(encoding="utf-8") == "Hello, world!"
    assert outside.read_text(encoding="utf-8") == "KEEP"
    assert not (git_repo / "alias_src").exists() and not (git_repo / "alias_src").is_symlink()
    assert not (git_repo / "alias_hello.txt").exists() and not (git_repo / "alias_hello.txt").is_symlink()
    assert not (git_repo / "link_outside").exists() and not (git_repo / "link_outside").is_symlink()


def test_rollback_handles_non_ascii_quoted_filenames_and_citrineignore(git_repo: Path):
    """rollback_to_checkpoint must revert non-ASCII/quoted paths and .citrineignore."""
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Citrine Test"
    env["GIT_AUTHOR_EMAIL"] = "test@citrine.local"
    env["GIT_COMMITTER_NAME"] = "Citrine Test"
    env["GIT_COMMITTER_EMAIL"] = "test@citrine.local"

    cafe_file = git_repo / "café.py"
    cafe_file.write_text("x = 1\n", encoding="utf-8")
    citrine_ignore = git_repo / ".citrineignore"
    citrine_ignore.write_text("*.tmp\n", encoding="utf-8")

    subprocess.run(["git", "add", "-A"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Add unicode and citrineignore"],
        cwd=git_repo,
        check=True,
        capture_output=True,
        env=env,
    )

    mgr = WorkspaceCheckpointManager()
    session_id = "test_sess_unicode"
    mgr.create_checkpoint(git_repo, session_id, turn=1)

    cafe_file.write_text("x = 2\n", encoding="utf-8")
    citrine_ignore.write_text("*.log\n", encoding="utf-8")
    added_quoted = git_repo / 'notes "é".txt'
    added_quoted.write_text("added\n", encoding="utf-8")

    reverted = mgr.rollback_to_checkpoint(git_repo, session_id, target_turn=1)

    assert "café.py" in reverted
    assert ".citrineignore" in reverted
    assert 'notes "é".txt' in reverted
    assert cafe_file.read_text(encoding="utf-8") == "x = 1\n"
    assert citrine_ignore.read_text(encoding="utf-8") == "*.tmp\n"
    assert not added_quoted.exists()


