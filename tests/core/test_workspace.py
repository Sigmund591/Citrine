# Citrine
# tests/core/test_workspace.py
# Purpose: Verify WorkspaceManager indexing, file tree generation, and critical file backups.

from pathlib import Path

import pytest

from src.core.workspace import WorkspaceManager, initialize_workspace


def test_initialize_workspace(tmp_path: Path):
    """Verify initialize_workspace performs one-shot setup and indexing."""
    install_citrine = tmp_path / "install" / ".citrine"
    install_citrine.mkdir(parents=True)
    (install_citrine / "config.default.yaml").write_text("llm: test", encoding="utf-8")

    ws_root = tmp_path / "workspace"
    ws_root.mkdir()
    (ws_root / "app.py").write_text("print('test')", encoding="utf-8")

    mgr = initialize_workspace(workspace_root=ws_root, install_dir=tmp_path / "install")
    assert isinstance(mgr, WorkspaceManager)

    # Local index generated
    file_tree = ws_root / ".citrine" / "FILE_TREE.md"
    assert file_tree.exists()
    assert "app.py" in file_tree.read_text(encoding="utf-8")

    # Master index updated
    master_index = install_citrine / "MASTER_INDEX.md"
    assert master_index.exists()
    assert str(ws_root.resolve()) in master_index.read_text(encoding="utf-8")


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


def test_workspace_context_resolve_path_traversal(tmp_path: Path):
    from src.tools.workspace_context import WorkspaceContext

    ctx = WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    with pytest.raises(ValueError, match="Path traversal denied"):
        ctx._resolve_path("../../etc/passwd")


def test_workspace_context_protects_install_dir_inside_workspace(tmp_path: Path):
    from src.tools.workspace_context import WorkspaceContext

    install_dir = tmp_path / ".venv" / "lib" / "citrine"
    install_dir.mkdir(parents=True)
    citrine_file = install_dir / "agent.py"
    citrine_file.write_text("agent code", encoding="utf-8")

    ctx = WorkspaceContext(workspace_root=tmp_path, install_dir=install_dir)
    with pytest.raises(ValueError, match="Access denied: Cannot modify Citrine installation files"):
        ctx.resolve_for_write(".venv/lib/citrine/agent.py")

    # Reading installation files must succeed without denial
    resolved_read = ctx.resolve_file(".venv/lib/citrine/agent.py")
    assert resolved_read == citrine_file.resolve()


def test_workspace_context_allows_modification_when_root_is_install_dir(tmp_path: Path):
    from src.tools.workspace_context import WorkspaceContext

    target = tmp_path / "src" / "agent.py"
    target.parent.mkdir(parents=True)
    target.write_text("agent code", encoding="utf-8")

    ctx = WorkspaceContext(workspace_root=tmp_path, install_dir=tmp_path)
    resolved = ctx._resolve_path("src/agent.py")
    assert resolved == target.resolve()

