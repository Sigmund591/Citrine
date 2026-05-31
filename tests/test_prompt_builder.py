# Citrine v0.0.8
# tests/test_prompt_builder.py
# Version: 1
# Purpose: Verifies PromptBuilder file-reading helpers and master index assembly.

import pytest
from pathlib import Path
from src.kernel.prompt_builder import PromptBuilder


@pytest.fixture
def prompts_dir(tmp_path):
    """Creates a minimal prompts directory structure."""
    d = tmp_path / ".citrine" / "prompts"
    d.mkdir(parents=True)
    (d / "identity.md").write_text("# Identity\nYou are Citrine.", encoding="utf-8")
    (d / "dream.md").write_text("# Dream\nBe helpful.", encoding="utf-8")
    (d / "agent.md").write_text("# Agent\nFormat rules here.", encoding="utf-8")
    (d / "workflows.md").write_text("# Workflows\nWorkflow steps.", encoding="utf-8")
    (d / "workspace.md").write_text("# Workspace\nWorkspace context.", encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# _read_optional
# ---------------------------------------------------------------------------

def test_read_optional_existing_file_returns_content():
    pb = PromptBuilder()
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("hello world")
        name = f.name
    try:
        pb = PromptBuilder()
        result = pb._read_optional(Path(name))
        assert "hello world" in result
    finally:
        os.unlink(name)


def test_read_optional_missing_file_returns_empty():
    pb = PromptBuilder()
    result = pb._read_optional(Path("/nonexistent/path/file.md"))
    assert result == ""


def test_read_optional_with_tag_name_wraps_content():
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("file contents")
        name = f.name
    try:
        pb = PromptBuilder()
        result = pb._read_optional(Path(name), tag_name="test_file.md")
        assert '<system_file name="test_file.md">' in result
        assert "file contents" in result
        assert "</system_file>" in result
    finally:
        os.unlink(name)


def test_read_optional_missing_file_with_tag_returns_empty():
    pb = PromptBuilder()
    result = pb._read_optional(Path("/no/such/file.md"), tag_name="ghost.md")
    assert result == ""


# ---------------------------------------------------------------------------
# build_master_index_prompt
# ---------------------------------------------------------------------------

def test_build_master_index_prompt_returns_string(prompts_dir):
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir)
    assert isinstance(result, str)
    assert len(result) > 0


def test_build_master_index_prompt_includes_identity(prompts_dir):
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir)
    assert "You are Citrine" in result


def test_build_master_index_prompt_respects_required_context(prompts_dir):
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir, required_context=["dream.md"])
    assert "Be helpful" in result


def test_build_master_index_prompt_excludes_unrequested_context(prompts_dir):
    pb = PromptBuilder()
    # Only request dream.md — workspace.md should NOT appear
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir, required_context=["dream.md"])
    assert "Workspace context" not in result


def test_build_master_index_prompt_agent_md_loaded_last(prompts_dir):
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir, required_context=["dream.md", "agent.md"])
    dream_pos = result.find("Be helpful")
    agent_pos = result.find("Format rules here")
    assert dream_pos < agent_pos, "agent.md must appear after dream.md (funnel ordering)"


def test_build_master_index_prompt_unknown_file_in_context_appended(prompts_dir):
    """Files not in the canonical funnel_order should still be appended if present."""
    (prompts_dir / ".citrine" / "prompts" / "custom.md").write_text("Custom file.", encoding="utf-8")
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir, required_context=["dream.md", "custom.md"])
    assert "Custom file" in result


def test_build_master_index_prompt_empty_workspace_does_not_crash(tmp_path):
    """Even with no prompt files present the builder must return a string."""
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(tmp_path, tmp_path)
    assert isinstance(result, str)


def test_build_master_index_prompt_default_context_is_empty(prompts_dir):
    """When required_context is None the default set must be empty and not include agent.md content."""
    pb = PromptBuilder()
    result = pb.build_master_index_prompt(prompts_dir, prompts_dir, required_context=None)
    assert "Format rules here" not in result


if __name__ == "__main__":
    pytest.main(["-v", __file__])
