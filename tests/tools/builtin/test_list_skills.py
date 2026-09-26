# Citrine v0.5.0
# tests/tools/builtin/test_list_skills.py
# Purpose: Verify the list_skills tool reads .citrine/workspace.yaml correctly
#          and returns name + description only (no file paths).

import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.append(str(Path(__file__).parent.parent.parent.parent))


def _make_executor(tmp_path):
    """Create a minimal mock ToolExecutor with workspace_root and install_dir."""
    executor = MagicMock()
    executor.workspace_root = tmp_path / "workspace"
    executor.install_dir = tmp_path / "install"
    executor.workspace_root.mkdir(exist_ok=True)
    executor.install_dir.mkdir(exist_ok=True)
    return executor


def _write_workspace_yaml(workspace_root, content):
    citrine_dir = workspace_root / ".citrine"
    citrine_dir.mkdir(exist_ok=True)
    (citrine_dir / "workspace.yaml").write_text(content, encoding="utf-8")


@pytest.mark.asyncio
async def test_list_skills_returns_names_and_descriptions(tmp_path):
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: code-intelligence
    description: "Codebase navigation and modification."
    path: software-development/code-intelligence/SKILL.md
  - name: version-control
    description: "Git operations."
    path: software-development/version-control/SKILL.md
""")

    with patch("src.tools.builtin.search_ops.get_executor", return_value=executor):
        from src.tools.builtin.search_ops import list_skills
        result = await list_skills()

    assert "code-intelligence" in result
    assert "Codebase navigation" in result
    assert "version-control" in result
    assert "Git operations" in result


@pytest.mark.asyncio
async def test_list_skills_hides_file_paths(tmp_path):
    """list_skills must NOT expose file paths — those are internal."""
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: code-intelligence
    description: "Codebase navigation."
    path: software-development/code-intelligence/SKILL.md
""")

    with patch("src.tools.builtin.search_ops.get_executor", return_value=executor):
        from src.tools.builtin.search_ops import list_skills
        result = await list_skills()

    assert "SKILL.md" not in result
    assert "software-development" not in result


@pytest.mark.asyncio
async def test_list_skills_missing_manifest(tmp_path):
    executor = _make_executor(tmp_path)
    # No .citrine/workspace.yaml created

    with patch("src.tools.builtin.search_ops.get_executor", return_value=executor):
        from src.tools.builtin.search_ops import list_skills
        result = await list_skills()

    assert "No skills registered" in result


@pytest.mark.asyncio
async def test_list_skills_empty_registry(tmp_path):
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, "skills: []")

    with patch("src.tools.builtin.search_ops.get_executor", return_value=executor):
        from src.tools.builtin.search_ops import list_skills
        result = await list_skills()

    assert "no skills registered" in result.lower()


@pytest.mark.asyncio
async def test_list_skills_malformed_yaml(tmp_path):
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, "skills:\n  - [invalid yaml structure")

    with patch("src.tools.builtin.search_ops.get_executor", return_value=executor):
        from src.tools.builtin.search_ops import list_skills
        result = await list_skills()

    assert "[ERROR]" in result or "[INFO]" in result
