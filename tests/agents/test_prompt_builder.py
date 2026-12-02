# Citrine
# tests/agents/test_prompt_builder.py

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.agents.prompt_builder import PromptBuilder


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
    assert "load_skill(name)" not in prompt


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

    builder = PromptBuilder()
    prompt = builder.build_master_index_prompt(workspace_root, install_dir)

    assert "You are Citrine." in prompt
    assert "<success_criteria>" in prompt


def test_prompt_injects_in_memory_environment(tmp_path):
    """Direct in-memory environment dictionary is formatted and wrapped in <environment>."""
    workspace_root = tmp_path / "workspace"
    install_dir = tmp_path / "install"
    workspace_root.mkdir()
    install_dir.mkdir()

    prompts_dir = install_dir / ".citrine" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "identity.md").write_text("You are Citrine.", encoding="utf-8")

    builder = PromptBuilder()
    env_data = {
        "current_time": "2026-09-12T23:55:00-04:00",
        "current_turn": 2,
        "git_branch": "main",
    }
    prompt = builder.build_master_index_prompt(
        workspace_root, install_dir, environment=env_data
    )

    assert "<environment>" in prompt
    assert "</environment>" in prompt
    assert "current_time: '2026-09-12T23:55:00-04:00'" in prompt or "current_time: 2026-09-12T23:55:00-04:00" in prompt
    assert "current_turn: 2" in prompt
    assert "git_branch: main" in prompt


def test_identity_prompt_xml_validity_and_progressive_disclosure():
    """Verify that the repository identity.md contains strictly valid XML
    and respects the progressive disclosure boundary (zero locked tools)."""
    import xml.etree.ElementTree as ET

    identity_file = Path(__file__).parent.parent.parent / ".citrine" / "prompts" / "identity.md"
    assert identity_file.exists(), f"Missing {identity_file}"

    text = identity_file.read_text(encoding="utf-8")
    start = text.find("<system_prompt>")
    end = text.rfind("</system_prompt>")
    assert start != -1 and end != -1, "Missing <system_prompt> tags in identity.md"

    xml_content = text[start : end + len("</system_prompt>")]

    # Must parse without XML syntax errors
    root = ET.fromstring(xml_content)
    assert root.tag == "system_prompt"

    # Progressive disclosure: Locked tools must never be exposed in identity.md
    locked_tools = [
        "get_project_outline",
        "find_by_name",
        "view_symbol",
        "run_bash_command",
        "run_python_snippet",
        "list_past_sessions",
        "read_past_session",
        "search_past_sessions",
    ]
    for tool_name in locked_tools:
        assert tool_name not in text, f"Locked tool '{tool_name}' leaked in identity.md"

    # Canonical base tools must be present
    assert "read_file" in text
    assert "update_scratchpad" in text
    assert "final_answer" in text


def test_frontmatter_with_embedded_triple_dashes_across_manifest_scribe_and_prompts():
    """Frontmatter containing '---' inside YAML values must parse cleanly across all 3 consumers."""
    from src.core.workspace_manifest import parse_skill_allowed_tools
    from src.memory.memory_scribe import MemoryScribe

    doc = (
        "---\n"
        "name: deploy-skill\n"
        'title: "Deploy --- Production Pipeline"\n'
        'description: "Phase 1 --- Phase 2 rollout"\n'
        "allowed-tools:\n"
        "  - run_bash_command\n"
        "  - read_file\n"
        "---\n"
        "# Deployment Guide\n"
        "Body line --- with dashes.\n"
    )

    assert parse_skill_allowed_tools(doc) == ["run_bash_command", "read_file"]

    meta, body = MemoryScribe.parse_frontmatter(doc)
    assert meta["title"] == "Deploy --- Production Pipeline"
    assert meta["description"] == "Phase 1 --- Phase 2 rollout"
    assert body.startswith("# Deployment Guide")

    stripped_body = PromptBuilder()._strip_frontmatter(doc)
    assert stripped_body.startswith("# Deployment Guide")
    assert "allowed-tools" not in stripped_body


