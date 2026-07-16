import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.kernel.prompt_builder import PromptBuilder


def test_prompt_does_not_contain_available_skills(tmp_path):
    """After the Discovery-Load refactor, the system prompt must NOT contain
    any <available_skills> block — skill discovery is now tool-driven."""
    workspace_root = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    workspace_root.mkdir()
    install_dir.mkdir()

    # Setup skills directory (would have produced an <available_skills> block before)
    skills_dir = install_dir / "skills"
    skills_dir.mkdir()
    vcs_dir = skills_dir / "software-development" / "version-control"
    vcs_dir.mkdir(parents=True)
    vcs_skill = vcs_dir / "SKILL.md"
    vcs_skill.write_text(
        "---\nname: version-control\ndescription: Git tools\n---\nGit rules",
        encoding="utf-8",
    )

    # Setup global prompts
    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "identity.md").write_text("You are Citrine.", encoding="utf-8")

    builder = PromptBuilder()
    prompt = builder.build_master_index_prompt(workspace_root, install_dir)

    assert "<available_skills>" not in prompt
    assert "</available_skills>" not in prompt
    assert "load_skill(skill_name)" not in prompt


def test_prompt_still_includes_identity_and_agents_md(tmp_path):
    """Core prompt layering (identity, AGENTS.md, success_criteria) must
    remain functional after removing the skills block."""
    workspace_root = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    workspace_root.mkdir()
    install_dir.mkdir()

    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "identity.md").write_text("You are Citrine.", encoding="utf-8")
    (prompts_dir / "success_criteria.md").write_text(
        "<success_criteria>\nMock criteria.\n</success_criteria>", encoding="utf-8"
    )

    agents_md = workspace_root / "AGENTS.md"
    agents_md.write_text("---\n---\nWorkspace rules here", encoding="utf-8")

    builder = PromptBuilder()
    prompt = builder.build_master_index_prompt(workspace_root, install_dir)

    assert "You are Citrine." in prompt
    assert "Workspace rules here" in prompt
    assert "<success_criteria>" in prompt
