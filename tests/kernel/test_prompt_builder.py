import sys
import yaml
from pathlib import Path
import pytest

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.kernel.prompt_builder import PromptBuilder

def test_prompt_builder_skills_filtering(tmp_path):
    workspace_root = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    
    workspace_root.mkdir()
    install_dir.mkdir()
    
    # 1. Setup mock skills
    skills_dir = install_dir / "skills"
    skills_dir.mkdir()
    
    vcs_dir = skills_dir / "software-development" / "version-control"
    vcs_dir.mkdir(parents=True)
    vcs_skill = vcs_dir / "SKILL.md"
    vcs_skill.write_text("---\nname: version-control\ndescription: Git tools\n---\nGit rules", encoding="utf-8")
    
    art_dir = skills_dir / "creative" / "ascii-art"
    art_dir.mkdir(parents=True)
    art_skill = art_dir / "SKILL.md"
    art_skill.write_text("---\nname: ascii-art\ndescription: Art tools\n---\nArt rules", encoding="utf-8")
    
    # Setup global prompts folder so build_master_index_prompt doesn't fail
    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "identity.md").write_text("You are Citrine.", encoding="utf-8")
    
    builder = PromptBuilder()
    
    # Test case A: No AGENTS.md file exists -> should display all skills
    prompt_a = builder.build_master_index_prompt(workspace_root, install_dir)
    assert "version-control" in prompt_a
    assert "ascii-art" in prompt_a

    # Test case B: AGENTS.md exists with specific skills list -> should filter skills
    agents_md = workspace_root / "AGENTS.md"
    agents_md.write_text(
        "---\n"
        "skills:\n"
        "  - version-control\n"
        "---\n"
        "Workspace rules here",
        encoding="utf-8"
    )
    
    # Reset builder cache for AGENTS.md or create new builder
    builder_b = PromptBuilder()
    prompt_b = builder_b.build_master_index_prompt(workspace_root, install_dir)
    
    assert "version-control" in prompt_b
    assert "ascii-art" not in prompt_b
    assert "Workspace rules here" in prompt_b
