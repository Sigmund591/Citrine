# Citrine v0.2.0
# tests/agents/test_scratchpad_enrichment.py
# Purpose: Unit tests for enriched scratchpad metrics in turn_bootstrap.py

import pytest
import yaml
from unittest.mock import MagicMock, patch
from src.agents.turn_bootstrap import bootstrap_turn


@pytest.mark.asyncio
async def test_bootstrap_turn_scratchpad_enrichment(tmp_path):
    scribe = MagicMock()
    scribe.session_id = "test_session_456"
    scribe.create_turn_context.return_value = tmp_path / "turns" / "turn_1"

    tool_registry = MagicMock()
    tool_registry.discovered_skills = ["code-intelligence"]

    session_log = MagicMock()
    session_log.events = []
    session_log.to_disk.return_value = {"events": []}

    prompt_builder = MagicMock()
    prompt_builder.build_master_index_prompt.return_value = "System prompt"

    workspace_root = tmp_path
    install_dir = tmp_path

    # Initialize a mock .git directory
    git_dir = workspace_root / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/feature-scratchpad\n", encoding="utf-8")

    with patch("subprocess.run") as mock_sub:
        mock_sub.return_value = MagicMock(returncode=0, stdout=" M file.py\n?? file2.py\n")
        setup = await bootstrap_turn(
            scribe,
            tool_registry,
            session_log,
            prompt_builder,
            "Test user goal",
            workspace_root=workspace_root,
            install_dir=install_dir,
            session_id="test_session_456",
            active_mode="agent",
        )

    scratchpad_path = workspace_root / ".citrine" / "sessions" / "test_session_456" / "scratchpad.yaml"
    assert scratchpad_path.exists()

    data = yaml.safe_load(scratchpad_path.read_text(encoding="utf-8"))

    assert data["session_id"] == "test_session_456"
    assert data["current_turn"] == 0
    assert data["current_workspace"] == str(tmp_path)
    assert "context_tokens_used" in data
    assert "context_window_limit" in data
    assert "context_utilization_pct" in data
    assert "active_backend" in data
    assert "active_model" in data
    assert data["unlocked_skills"] == ["code-intelligence"]
    assert data["git_branch"] == "feature-scratchpad"
    assert data["git_dirty_files_count"] == 2
