# Citrine v0.5.0
# tests/core/test_probes.py
# Purpose: Unit tests for hardware, OS, memory, and model discovery probes in src.core.probes.

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from src.core.probes import (
    get_memory_metrics,
    get_pulled_models,
    get_system_info,
    is_ast_available,
    is_tui_available,
    is_web_available,
    load_murmurs,
)


def test_get_memory_metrics(tmp_path: Path):
    """Verify get_memory_metrics computes line and document counts correctly."""
    mem_dir = tmp_path / ".citrine" / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / "MEMORY.md").write_text("line 1\nline 2\nline 3\n", encoding="utf-8")
    (mem_dir / "USER.md").write_text("user line 1\nuser line 2\n", encoding="utf-8")

    domain_dir = mem_dir / "domain"
    domain_dir.mkdir()
    (domain_dir / "doc1.md").write_text("content", encoding="utf-8")
    (domain_dir / "doc2.md").write_text("content", encoding="utf-8")

    tools_dir = mem_dir / "tools"
    tools_dir.mkdir()
    (tools_dir / "tool1.md").write_text("content", encoding="utf-8")

    metrics = get_memory_metrics(tmp_path)
    assert metrics["index_lines"] == 3
    assert metrics["user_lines"] == 2
    assert metrics["docs_count"] == 3


def test_load_murmurs_custom_and_fallback(tmp_path: Path):
    """Verify load_murmurs parses murmurs.yaml or provides fallback message."""
    fake_inst = tmp_path / "install"
    fallback = load_murmurs(tmp_path, install_dir=fake_inst)
    assert len(fallback) == 1
    assert "Citrine is ready" in fallback[0]

    citrine_dir = tmp_path / ".citrine"
    citrine_dir.mkdir(parents=True, exist_ok=True)
    murmurs_file = citrine_dir / "murmurs.yaml"
    murmurs_file.write_text(yaml.dump({"murmurs": ["[dim]✦ Thinking...[/dim]"]}), encoding="utf-8")

    loaded = load_murmurs(tmp_path, install_dir=fake_inst)
    assert loaded == ["Thinking..."]


def test_get_system_info(tmp_path: Path):
    """Verify get_system_info constructs aggregate diagnostic dictionary."""
    mock_reg = MagicMock()
    mock_reg.unlocked_tools = {"read_file", "final_answer"}
    mock_reg.disabled_tools = {"bash"}
    mock_reg.disabled_skills = {"git"}

    info = get_system_info(workspace_root=tmp_path, tool_registry=mock_reg)
    assert info["workspace"] == str(tmp_path)
    assert info["workspace_name"] == tmp_path.name
    assert "read_file" in info["tools"]
    assert "final_answer" not in info["tools"]
    assert info["disabled_tools"] == ["bash"]
    assert info["disabled_skills"] == ["git"]
    assert "memory" in info
    assert "murmurs" in info


@pytest.mark.asyncio
async def test_get_pulled_models_with_config():
    """Verify get_pulled_models extracts configured models and current model."""
    with patch("src.core.config.get") as mock_get, \
         patch("httpx.AsyncClient.get", side_effect=Exception("network down")):
        mock_get.side_effect = lambda k, d=None: {
            "llm.citrine_model": "test-qwen",
            "llm.active_backend": "ollama",
            "llm.backends": {
                "ollama": {"models": ["model-a", "model-b"]},
            },
        }.get(k, d)

        models = await get_pulled_models()
        model_names = [m["name"] for m in models]
        assert "model-a" in model_names
        assert "model-b" in model_names
        assert "test-qwen" in model_names


def test_web_system_telemetry_shim():
    """Verify src.web.system_telemetry backward-compatibility re-exports match src.core.probes."""
    import src.web.system_telemetry as shim

    assert shim.get_memory_metrics is get_memory_metrics
    assert shim.get_system_info is get_system_info
    assert shim.get_pulled_models is get_pulled_models
    assert shim.is_ast_available is is_ast_available
    assert shim.is_tui_available is is_tui_available
    assert shim.is_web_available is is_web_available
    assert shim.load_murmurs is load_murmurs


def test_is_ast_available():
    """Verify is_ast_available detects tree-sitter installation and handles missing spec."""
    import importlib.util

    # Dynamic check against current venv
    expected = importlib.util.find_spec("tree_sitter") is not None
    assert is_ast_available() is expected

    # Mocked check when tree_sitter is not installed
    with patch.object(importlib.util, "find_spec", return_value=None):
        assert is_ast_available() is False

    # Mocked check when find_spec raises an exception
    with patch.object(importlib.util, "find_spec", side_effect=ImportError("broken")):
        assert is_ast_available() is False


def test_is_tui_available():
    """Verify is_tui_available detects textual installation and handles missing spec."""
    import importlib.util

    # Dynamic check against current venv
    expected = importlib.util.find_spec("textual") is not None
    assert is_tui_available() is expected

    # Mocked check when textual is not installed
    with patch.object(importlib.util, "find_spec", return_value=None):
        assert is_tui_available() is False

    # Mocked check when find_spec raises an exception
    with patch.object(importlib.util, "find_spec", side_effect=ImportError("broken")):
        assert is_tui_available() is False


def test_is_web_available():
    """Verify is_web_available detects web dependencies and handles missing specs."""
    import importlib.util

    # Dynamic check against current venv
    expected = bool(
        importlib.util.find_spec("fastapi") is not None
        and importlib.util.find_spec("uvicorn") is not None
        and importlib.util.find_spec("websockets") is not None
    )
    assert is_web_available() is expected

    # Mocked check when fastapi is missing
    def mock_find_spec_no_fastapi(name: str):
        if name == "fastapi":
            return None
        return MagicMock()

    with patch.object(importlib.util, "find_spec", side_effect=mock_find_spec_no_fastapi):
        assert is_web_available() is False

    # Mocked check when uvicorn is missing
    def mock_find_spec_no_uvicorn(name: str):
        if name == "uvicorn":
            return None
        return MagicMock()

    with patch.object(importlib.util, "find_spec", side_effect=mock_find_spec_no_uvicorn):
        assert is_web_available() is False

    # Mocked check when websockets is missing
    def mock_find_spec_no_websockets(name: str):
        if name == "websockets":
            return None
        return MagicMock()

    with patch.object(importlib.util, "find_spec", side_effect=mock_find_spec_no_websockets):
        assert is_web_available() is False

    # Mocked check when find_spec raises an exception
    with patch.object(importlib.util, "find_spec", side_effect=ImportError("broken")):
        assert is_web_available() is False


def test_get_active_model_and_resolve_backend():
    from src.core import config as citrine_config

    assert citrine_config.get_active_model({"citrine_model": "gpt-4o"}) == "gpt-4o"
    assert citrine_config.resolve_backend_for_model("gpt-4o") == "openai"
    assert citrine_config.resolve_backend_for_model("claude-3-5-sonnet") == "anthropic"
    assert citrine_config.resolve_backend_for_model("gemini-2.0-flash") == "google"
    assert citrine_config.resolve_backend_for_model("qwen3.5_9b_citrine:latest") == "ollama"
