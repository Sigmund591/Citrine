# Citrine v0.3.0
# tests/core/test_workspace.py
# Purpose: Verify WorkspaceManager indexing, file tree generation, and critical file backups.

import pytest
from pathlib import Path
from src.core.workspace import WorkspaceManager


def test_generate_local_index_same_root_and_install_dir(tmp_path: Path):
    """Verify FILE_TREE.md is generated even when root == install_dir."""
    # Setup dummy directory structure
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Agents Rulebook", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("git config", encoding="utf-8")

    mgr = WorkspaceManager(tmp_path, tmp_path)
    mgr.generate_local_index()

    tree_path = tmp_path / ".citrine" / "FILE_TREE.md"
    assert tree_path.exists()
    content = tree_path.read_text(encoding="utf-8")
    assert "# LOCAL PROJECT FILE TREE" in content
    assert "AGENTS.md" in content
    assert "src/" in content
    assert "main.py" in content
    # .git should be ignored
    assert ".git" not in content


def test_generate_local_index_respects_max_depth(tmp_path: Path, monkeypatch):
    """Verify directory traversal stops at max_depth."""
    deep_dir = tmp_path / "level1" / "level2" / "level3"
    deep_dir.mkdir(parents=True)
    (deep_dir / "deep_file.txt").write_text("deep", encoding="utf-8")

    monkeypatch.setattr("src.core.config.get", lambda key, default=None: 2 if key == "workspace.tree_max_depth" else default)

    mgr = WorkspaceManager(tmp_path, tmp_path)
    mgr.generate_local_index()

    tree_path = tmp_path / ".citrine" / "FILE_TREE.md"
    content = tree_path.read_text(encoding="utf-8")
    assert "level1/" in content
    assert "level2/" in content
    # level 3 and beyond should be omitted
    assert "deep_file.txt" not in content
