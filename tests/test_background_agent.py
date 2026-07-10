# tests/test_background_agent.py
# Tests for the BackgroundAgent base class and its subclasses.
#
# Covers:
#   - _extract_tool_calls parses string and dict argument payloads
#   - _extract_tool_calls is resilient to malformed entries
#   - DreamLoop and WorkspaceWikiLoop inherit from BackgroundAgent
#   - Single KernelAdapter instantiation (no per-class duplication)

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.background_agent import BackgroundAgent


# ── Minimal concrete subclass for testing ─────────────────────────────────────

class ConcreteAgent(BackgroundAgent):
    _logger_name = "test_agent"

    async def run(self) -> None:
        pass


@pytest.fixture
def agent(tmp_path):
    """Create a ConcreteAgent with a mocked KernelAdapter."""
    with patch("src.agents.background_agent.KernelAdapter") as MockKernel:
        instance = MockKernel.return_value
        instance.config = {
            "citrine_model": "test-model",
            "max_output_tokens": 4096,
            "context_window": 8192,
        }
        a = ConcreteAgent(
            workspace_root=tmp_path,
            install_dir=tmp_path,
        )
    return a


# ── _extract_tool_calls ───────────────────────────────────────────────────────

def test_extract_tool_calls_string_args(agent):
    """Parses string-encoded JSON arguments correctly."""
    response = MagicMock()
    response.tool_calls = [
        {"function": {"name": "my_tool", "arguments": json.dumps({"key": "value"})}}
    ]
    result = agent._extract_tool_calls(response)
    assert len(result) == 1
    assert result[0]["name"] == "my_tool"
    assert result[0]["args"] == {"key": "value"}


def test_extract_tool_calls_dict_args(agent):
    """Passes through already-parsed dict arguments."""
    response = MagicMock()
    response.tool_calls = [
        {"function": {"name": "another_tool", "arguments": {"foo": "bar"}}}
    ]
    result = agent._extract_tool_calls(response)
    assert result[0]["args"] == {"foo": "bar"}


def test_extract_tool_calls_empty(agent):
    """Returns empty list when no tool_calls are present."""
    response = MagicMock()
    response.tool_calls = []
    assert agent._extract_tool_calls(response) == []


def test_extract_tool_calls_no_attribute(agent):
    """Returns empty list when response has no tool_calls attribute."""
    response = object()  # no tool_calls attr
    assert agent._extract_tool_calls(response) == []


def test_extract_tool_calls_malformed_json(agent):
    """Logs error and skips malformed entries without crashing."""
    response = MagicMock()
    response.tool_calls = [
        {"function": {"name": "broken", "arguments": "NOT VALID JSON{"}}
    ]
    result = agent._extract_tool_calls(response)
    assert result == []  # malformed entry skipped


def test_extract_tool_calls_multiple(agent):
    """Parses multiple tool calls in sequence."""
    response = MagicMock()
    response.tool_calls = [
        {"function": {"name": "tool_a", "arguments": json.dumps({"x": 1})}},
        {"function": {"name": "tool_b", "arguments": json.dumps({"y": 2})}},
    ]
    result = agent._extract_tool_calls(response)
    assert len(result) == 2
    assert result[0]["name"] == "tool_a"
    assert result[1]["name"] == "tool_b"


# ── _call_with_tools ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_call_with_tools_returns_parsed_calls(tmp_path):
    """_call_with_tools should call kernel.generate and return parsed tool calls."""
    with patch("src.agents.background_agent.KernelAdapter") as MockKernel:
        mock_response = MagicMock()
        mock_response.tool_calls = [
            {"function": {"name": "do_something", "arguments": json.dumps({"param": "val"})}}
        ]
        instance = MockKernel.return_value
        instance.config = {
            "citrine_model": "test-model",
            "max_output_tokens": 4096,
            "context_window": 8192,
        }
        instance.generate = AsyncMock(return_value=mock_response)

        a = ConcreteAgent(workspace_root=tmp_path, install_dir=tmp_path)
        result = await a._call_with_tools("Test prompt", tools=[])

    assert len(result) == 1
    assert result[0] == {"name": "do_something", "args": {"param": "val"}}


# ── Inheritance: DreamLoop and WorkspaceWikiLoop ──────────────────────────────

def test_dream_loop_inherits_from_background_agent(tmp_path):
    with patch("src.agents.background_agent.KernelAdapter") as MockKernel:
        instance = MockKernel.return_value
        instance.config = {
            "citrine_model": "test-model",
            "max_output_tokens": 4096,
            "context_window": 8192,
            "dreamer_temperature": 0.7,
            "memory": {"promotion_threshold": 100, "staging_dirs": ["domain", "tools"]},
        }
        from src.agents.dream_loop import DreamLoop
        loop = DreamLoop(workspace_root=tmp_path, install_dir=tmp_path)

    assert isinstance(loop, BackgroundAgent)
    assert loop.model == "test-model"
    assert loop.context_window == 8192


def test_wiki_loop_inherits_from_background_agent(tmp_path):
    with (
        patch("src.agents.background_agent.KernelAdapter") as MockKernel,
        patch("src.core.config.get", return_value=15000),
    ):
        instance = MockKernel.return_value
        instance.config = {
            "citrine_model": "test-model",
            "max_output_tokens": 4096,
            "context_window": 8192,
        }
        from src.agents.wiki_loop import WorkspaceWikiLoop
        wiki = WorkspaceWikiLoop(workspace_root=tmp_path, install_dir=tmp_path)

    assert isinstance(wiki, BackgroundAgent)
    assert wiki.model == "test-model"
