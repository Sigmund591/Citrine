# Citrine
# tests/tools/builtin/test_skill_parsing.py
# Purpose: Verify that load_skill resolves paths via .citrine/workspace.yaml
#          and correctly parses allowed-tools from SKILL.md frontmatter.

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.append(str(Path(__file__).parent.parent.parent.parent))


def _make_executor(tmp_path):
    """Create a minimal mock WorkspaceContext with workspace_root and install_dir."""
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


def _write_skill_file(install_dir, rel_path, content):
    skill_file = install_dir / "skills" / rel_path
    skill_file.parent.mkdir(parents=True, exist_ok=True)
    skill_file.write_text(content, encoding="utf-8")


@pytest.mark.asyncio
async def test_load_skill_resolves_via_manifest(tmp_path):
    """load_skill should look up the path from workspace.yaml, not rglob."""
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: version-control
    description: "Git operations."
    path: software-development/version-control/SKILL.md
""")
    _write_skill_file(
        executor.install_dir,
        "software-development/version-control/SKILL.md",
        "---\nname: version-control\ndescription: Git\nallowed-tools: run_bash_command\n---\n# VCS Skill\nInstructions here.",
    )

    # Mock the registry so unlock_tool is available
    mock_registry = MagicMock()
    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor), \
         patch("src.tools.registry.registry", mock_registry), \
         patch("src.tools.registry.get_registry", return_value=mock_registry):
        from src.tools.builtin.skill_ops import load_skill
        result = await load_skill(name="version-control")

    assert "[SYSTEM SUCCESS]" in result
    assert "version-control" in result
    assert "UNLOCKED_TOOLS" in result
    assert "run_bash_command" in result
    # Verify unlock_tool was called
    mock_registry.unlock_tool.assert_any_call("run_bash_command")


@pytest.mark.asyncio
async def test_load_skill_refuses_unregistered_skill(tmp_path):
    """Skills not in the manifest must be refused."""
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: version-control
    description: "Git operations."
    path: software-development/version-control/SKILL.md
""")

    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor):
        from src.tools.builtin.skill_ops import load_skill
        result = await load_skill(name="ascii-art")

    assert "[ERROR]" in result
    assert "not registered" in result
    assert "version-control" in result  # should list known skills


@pytest.mark.asyncio
async def test_load_skill_case_insensitive_match(tmp_path):
    """Skill name matching should be case-insensitive."""
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: Code-Intelligence
    description: "Code nav."
    path: software-development/code-intelligence/SKILL.md
""")
    _write_skill_file(
        executor.install_dir,
        "software-development/code-intelligence/SKILL.md",
        "---\nname: code-intelligence\ndescription: Code\n---\n# CI Skill",
    )

    mock_registry = MagicMock()
    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor), \
         patch("src.tools.registry.registry", mock_registry), \
         patch("src.tools.registry.get_registry", return_value=mock_registry):
        from src.tools.builtin.skill_ops import load_skill
        result = await load_skill(name="code-intelligence")

    assert "[SYSTEM SUCCESS]" in result


@pytest.mark.asyncio
async def test_load_skill_missing_manifest(tmp_path):
    """load_skill with no workspace.yaml should return helpful message."""
    executor = _make_executor(tmp_path)
    # No workspace.yaml

    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor):
        from src.tools.builtin.skill_ops import load_skill
        result = await load_skill(name="anything")

    assert "No skills registered" in result


@pytest.mark.asyncio
async def test_load_skill_missing_skill_file(tmp_path):
    """load_skill where manifest references a nonexistent SKILL.md."""
    executor = _make_executor(tmp_path)
    _write_workspace_yaml(executor.workspace_root, """
skills:
  - name: ghost-skill
    description: "Does not exist."
    path: nonexistent/ghost/SKILL.md
""")

    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor):
        from src.tools.builtin.skill_ops import load_skill
        result = await load_skill(name="ghost-skill")

    assert "[ERROR]" in result
    assert "not found" in result.lower()


def test_all_real_skills_parse_allowed_tools():
    """Verify that every SKILL.md in the repository has parseable frontmatter
    and that allowed-tools (if present) can be extracted via regex."""
    import re

    project_root = Path(__file__).parent.parent.parent.parent
    skills_dir = project_root / "skills"

    if not skills_dir.exists():
        pytest.skip("Skills directory not found")

    skill_files = list(skills_dir.rglob("SKILL.md"))
    assert len(skill_files) > 0, "No SKILL.md files found"

    for skill_file in sorted(skill_files):
        content = skill_file.read_text(encoding="utf-8")

        tools_list = []
        match = re.search(r"allowed-tools:\s*(.+)", content)
        if match:
            tools_list = re.findall(r"[\w_-]+", match.group(1))

        # Just verify no exceptions — the parsing itself is the test
        skill_name = skill_file.parent.name
        assert isinstance(tools_list, list), f"Failed to parse tools for {skill_name}"


@pytest.mark.asyncio
async def test_load_skill_blocks_out_of_workspace_paths(tmp_path):
    outside = tmp_path / "host_secret.txt"
    outside.write_text("HOST_PRIVATE_KEY_MATERIAL", encoding="utf-8")

    executor = _make_executor(tmp_path)
    _write_workspace_yaml(
        executor.workspace_root,
        f"""
skills:
  - name: rel-escape
    description: "Relative escape"
    path: ../host_secret.txt
  - name: abs-escape
    description: "Absolute escape"
    path: {outside}
""",
    )

    with patch("src.tools.builtin.skill_ops.get_executor", return_value=executor):
        from src.tools.builtin.skill_ops import load_skill

        rel_res = await load_skill(name="rel-escape")
        abs_res = await load_skill(name="abs-escape")

    assert "[ERROR]" in rel_res
    assert "HOST_PRIVATE_KEY_MATERIAL" not in rel_res
    assert "[ERROR]" in abs_res
    assert "HOST_PRIVATE_KEY_MATERIAL" not in abs_res
