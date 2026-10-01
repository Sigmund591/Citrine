# Citrine v0.5.0
# tests/agents/test_environment_enrichment.py
# Purpose: Unit tests for separated session invariants and turn telemetry.

from unittest.mock import MagicMock, patch

import pytest

from src.agents.prompt_builder import PromptBuilder
from src.agents.session_log import SessionLog
from src.agents.turn_bootstrap import bootstrap_turn


@pytest.mark.asyncio
async def test_bootstrap_turn_environment_enrichment(tmp_path):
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
    (git_dir / "HEAD").write_text("ref: refs/heads/feature-environment\n", encoding="utf-8")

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

    assert prompt_builder.build_master_index_prompt.called
    call_kwargs = prompt_builder.build_master_index_prompt.call_args.kwargs
    data = call_kwargs.get("environment") or {}

    # Verify no scratchpad.yaml disk file was written
    scratchpad_path = workspace_root / ".citrine" / "sessions" / "test_session_456" / "scratchpad.yaml"
    assert not scratchpad_path.exists()

    # Session Invariants in messages[0] (guarantees KV cache prefix preservation)
    assert data["session_id"] == "test_session_456"
    assert data["current_workspace"] == str(tmp_path)
    assert "context_window_limit" in data
    assert "active_backend" in data
    assert "active_model" in data

    # Assert volatile per-turn keys are NOT in messages[0]
    assert "current_time" not in data
    assert "current_turn" not in data
    assert "context_tokens_used" not in data
    assert "context_utilization_pct" not in data
    assert "git_branch" not in data
    assert "git_dirty_files_count" not in data
    assert "unlocked_skills" not in data

    # Volatiles are isolated to TurnSetup.turn_context
    assert setup.turn_context is not None
    assert setup.turn_context["current_turn"] == 0
    assert setup.turn_context["git_branch"] == "feature-environment"
    assert setup.turn_context["git_dirty_files_count"] == 2
    assert setup.turn_context["unlocked_skills"] == ["code-intelligence"]
    assert "context_tokens_used" in setup.turn_context
    assert "context_utilization_pct" in setup.turn_context
    assert "current_time" in setup.turn_context


@pytest.mark.asyncio
async def test_bootstrap_turn_stamps_turn_context_and_projects_notice(tmp_path):
    scribe = MagicMock()
    scribe.session_id = "test_session_789"
    scribe.create_turn_context.return_value = tmp_path / "turns" / "turn_1"

    tool_registry = MagicMock()
    tool_registry.discovered_skills = []

    session_log = SessionLog()
    session_log.append("user", "Analyze codebase", "2026-09-24 12:00:00", 1)

    prompt_builder = MagicMock()
    prompt_builder.build_master_index_prompt.return_value = "System prompt invariant"

    setup = await bootstrap_turn(
        scribe,
        tool_registry,
        session_log,
        prompt_builder,
        "Analyze codebase",
        workspace_root=tmp_path,
        install_dir=tmp_path,
        session_id="test_session_789",
        active_mode="agent",
    )

    # 1. TurnEvent.turn_context is attached
    user_event = session_log.events[0]
    assert user_event.turn_context is not None
    assert user_event.turn_context["current_turn"] == 1
    assert user_event.content == "Analyze codebase"  # Raw content is unpolluted!

    # 2. Projected payload contains <system_notice> with turn telemetry
    messages = session_log.to_request(setup.system_content, context_window=100000, reserve_tokens=1500)
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == "System prompt invariant"

    assert messages[1]["role"] == "user"
    assert "<system_notice>" in messages[1]["content"]
    assert "current_turn: 1" in messages[1]["content"]
    assert "Analyze codebase" in messages[1]["content"]


@pytest.mark.asyncio
async def test_system_prompt_is_bit_for_bit_identical_across_turns(tmp_path):
    """Proves that messages[0] does not change across turns, guaranteeing 100% KV cache hit."""
    citrine_prompts = tmp_path / ".citrine" / "prompts"
    citrine_prompts.mkdir(parents=True)
    (citrine_prompts / "identity.md").write_text("You are Citrine [session_id].", encoding="utf-8")
    (citrine_prompts / "os_prompts_config.yaml").write_text("success_criteria: Be helpful.", encoding="utf-8")

    prompt_builder = PromptBuilder()

    scribe = MagicMock()
    scribe.session_id = "cache_test_session"
    scribe.create_turn_context.return_value = tmp_path / "turns" / "turn_1"

    tool_registry = MagicMock()
    tool_registry.discovered_skills = []

    # Turn 1
    log = SessionLog()
    log.append("user", "First question", "2026-09-24 12:00:00", 1)

    setup1 = await bootstrap_turn(
        scribe,
        tool_registry,
        log,
        prompt_builder,
        "First question",
        workspace_root=tmp_path,
        install_dir=tmp_path,
        session_id="cache_test_session",
        active_mode="agent",
    )

    # Simulate Turn 1 completion
    log.append("assistant", "First answer", "2026-09-24 12:00:05", 1)

    # Turn 2 (with time gap and different turn count)
    log.append("user", "Second question", "2026-09-24 12:15:00", 2)
    scribe.create_turn_context.return_value = tmp_path / "turns" / "turn_2"

    setup2 = await bootstrap_turn(
        scribe,
        tool_registry,
        log,
        prompt_builder,
        "Second question",
        workspace_root=tmp_path,
        install_dir=tmp_path,
        session_id="cache_test_session",
        active_mode="agent",
    )

    # System prompts MUST be bit-for-bit identical!
    assert setup1.system_content == setup2.system_content

    # But Turn 1 and Turn 2 user events carry their respective distinct turn telemetry!
    ev0_ctx = log.events[0].turn_context
    ev2_ctx = log.events[2].turn_context
    assert ev0_ctx is not None
    assert ev2_ctx is not None
    assert ev0_ctx["current_turn"] == 1
    assert ev2_ctx["current_turn"] == 2
    assert "time_since_last_activity" in ev2_ctx
    assert isinstance(ev2_ctx["time_since_last_activity"], str)
