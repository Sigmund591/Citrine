# Citrine
# tests/core/test_probes.py
# Purpose: Unit tests for hardware, OS, memory, and model discovery probes in src.core.probes.

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml

from src.core.probes import (
    get_git_status,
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
    assert "git" not in info


def test_get_system_info_does_not_spawn_git(tmp_path: Path):
    """get_system_info is called synchronously from async web handlers; it must not run git."""
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    with patch("subprocess.run") as mock_run:
        get_system_info(workspace_root=tmp_path, tool_registry=MagicMock())
    git_calls = [c for c in mock_run.call_args_list if c.args and c.args[0][:1] == ["git"]]
    assert git_calls == []


def test_get_git_status_non_git_directory(tmp_path: Path):
    """Verify get_git_status returns (None, None) for non-git directories."""
    branch, dirty = get_git_status(tmp_path)
    assert branch is None
    assert dirty is None


def test_get_git_status_clean_repo(tmp_path: Path):
    """Verify get_git_status returns branch name and 0 dirty files for clean repo."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        branch, dirty = get_git_status(tmp_path)
        assert branch == "main"
        assert dirty == 0
        mock_run.assert_called_once_with(
            ["git", "status", "--porcelain"],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            timeout=1.0,
        )


def test_get_git_status_dirty_repo(tmp_path: Path):
    """Verify get_git_status counts uncommitted and untracked files."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/feature/probe-consolidation\n", encoding="utf-8")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=" M src/core/probes.py\n?? tests/core/test_git.py\n D old_file.py\n",
        )
        branch, dirty = get_git_status(tmp_path)
        assert branch == "feature/probe-consolidation"
        assert dirty == 3


def test_get_git_status_detached_head(tmp_path: Path):
    """Verify get_git_status truncates detached commit SHA to 8 characters."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("e4d3c2b1a0f987654321fedcba09876543210000\n", encoding="utf-8")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        branch, dirty = get_git_status(tmp_path)
        assert branch == "e4d3c2b1"
        assert dirty == 0


def test_get_git_status_worktree_file_pointer(tmp_path: Path):
    """Verify get_git_status resolves worktree .git file pointers."""
    common_git_dir = tmp_path / "actual_git_dir"
    common_git_dir.mkdir(parents=True, exist_ok=True)
    (common_git_dir / "HEAD").write_text("ref: refs/heads/worktree-branch\n", encoding="utf-8")

    worktree_dir = tmp_path / "worktree"
    worktree_dir.mkdir(parents=True, exist_ok=True)
    (worktree_dir / ".git").write_text(f"gitdir: {common_git_dir}\n", encoding="utf-8")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        branch, dirty = get_git_status(worktree_dir)
        assert branch == "worktree-branch"
        assert dirty == 0


def test_get_git_status_error_and_timeout(tmp_path: Path):
    """Verify get_git_status handles timeout or execution errors gracefully."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    # Non-zero returncode falls back to (branch, 0)
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=128, stdout="")
        branch, dirty = get_git_status(tmp_path)
        assert branch == "main"
        assert dirty == 0

    # Subprocess exception returns (None, None)
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="git", timeout=1.0)):
        branch, dirty = get_git_status(tmp_path)
        assert branch is None
        assert dirty is None


def test_get_git_status_default_workspace(tmp_path: Path):
    """Verify get_git_status defaults to WORKSPACE_ROOT when workspace_root is None."""
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/default-root\n", encoding="utf-8")

    with (
        patch("src.core.probes.WORKSPACE_ROOT", tmp_path),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = MagicMock(returncode=0, stdout=" M a.py\n")
        branch, dirty = get_git_status(None)

    assert branch == "default-root"
    assert dirty == 1
    assert mock_run.call_args.kwargs["cwd"] == str(tmp_path)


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
    expected = (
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
    assert citrine_config.resolve_backend_for_model("o3-mini") == "openai"
    assert citrine_config.resolve_backend_for_model("claude-3-5-sonnet") == "anthropic"
    assert citrine_config.resolve_backend_for_model("gemini-2.0-flash") == "gemini"
    assert citrine_config.resolve_backend_for_model("qwen3.5_9b_citrine:latest") == "ollama"

    # Vendor/model slugs route to OpenRouter (even when not in default fallback catalog)
    assert citrine_config.resolve_backend_for_model("anthropic/claude-sonnet-4.5") == "openrouter"
    assert citrine_config.resolve_backend_for_model("anthropic/claude-3.7-sonnet") == "openrouter"
    assert citrine_config.resolve_backend_for_model("openai/gpt-4o") == "openrouter"
    assert citrine_config.resolve_backend_for_model("google/gemini-2.5-pro") == "openrouter"

    # Verify override_cfg with flat backends dict (B6 fix)
    flat_cfg = {"backends": {"custom_ollama": {"models": ["custom-model"]}}}
    assert citrine_config.resolve_backend_for_model("custom-model", flat_cfg) == "custom_ollama"


def test_get_active_backend_and_context_window():
    from src.core import config as citrine_config

    # Active backend resolution precedence
    assert citrine_config.get_active_backend({"active_backend": "openrouter", "backend": "ollama"}) == "openrouter"
    assert citrine_config.get_active_backend({"backend": "gemini"}) == "gemini"
    assert citrine_config.get_active_backend(model="gpt-4o") == "openai"
    assert citrine_config.get_active_backend(model="claude-3-5-sonnet") == "anthropic"

    # Context window & max output tokens resolution
    assert citrine_config.get_active_context_window({"context_window": 128000}) == 128000
    assert citrine_config.get_active_context_window({"llm": {"context_window": 256000}}) == 256000
    assert citrine_config.get_active_context_window() == int(citrine_config.get("llm.context_window", 65535))
    assert citrine_config.get_active_max_output_tokens({"max_output_tokens": 16384}) == 16384
    assert citrine_config.get_active_max_output_tokens({"llm": {"max_output_tokens": 8192}}) == 8192
    assert citrine_config.get_active_max_output_tokens() == int(citrine_config.get("llm.max_output_tokens", 32768))

    # Verify fallback defaults when unconfigured
    with patch("src.core.config.get", return_value=None):
        assert citrine_config.get_active_context_window() == 65535
        assert citrine_config.get_active_max_output_tokens() == 32768


def test_reasoning_helpers_and_predicates():
    from src.core.config import is_reasoning_disabled, normalize_reasoning_effort

    assert is_reasoning_disabled("none") is True
    assert is_reasoning_disabled("off") is True
    assert is_reasoning_disabled("disabled") is True
    assert is_reasoning_disabled("low") is False
    assert is_reasoning_disabled("medium") is False
    assert is_reasoning_disabled("high") is False
    assert is_reasoning_disabled(None) is False

    assert normalize_reasoning_effort("OFF") == "none"
    assert normalize_reasoning_effort("none") == "none"
    assert normalize_reasoning_effort("High") == "high"
    assert normalize_reasoning_effort(None) is None


def test_apply_model_selection_resets_stale_effort():
    from src.core.config import apply_model_selection

    cfg: dict[str, Any] = {
        "citrine_model": "model-a",
        "backend": "openai",
        "reasoning_effort": "high",
        "enable_model_thinking": True,
        "reasoning_tokens": 2048,
    }

    # Switch to model-b without explicit effort -> resets stale reasoning
    cfg = apply_model_selection(cfg, model="model-b", backend="ollama")
    assert cfg["citrine_model"] == "model-b"
    assert cfg["backend"] == "ollama"
    assert "reasoning_effort" not in cfg
    assert "reasoning_tokens" not in cfg
    assert cfg["enable_model_thinking"] is True

    # Explicit effort "none" / "off" sets thinking False
    cfg = apply_model_selection(cfg, model="model-b", reasoning_effort="off")
    assert cfg["reasoning_effort"] == "none"
    assert cfg["enable_model_thinking"] is False

    # Explicit effort "high" sets thinking True
    cfg = apply_model_selection(cfg, model="model-b", reasoning_effort="high")
    assert cfg["reasoning_effort"] == "high"
    assert cfg["enable_model_thinking"] is True


def test_apply_model_selection_token_limits():
    from src.core.config import apply_model_selection, get_model_limits

    cfg: dict[str, Any] = {}
    cfg = apply_model_selection(
        cfg,
        model="test-model",
        context_window=32768,
        max_output_tokens=8192,
    )
    assert cfg["context_window"] == 32768
    assert cfg["max_output_tokens"] == 8192

    limits = get_model_limits(cfg)
    assert limits == {"context_window": 32768, "max_output_tokens": 8192}


def test_get_backends_config_hierarchy():
    from src.core.config import get_backends_config

    # Direct "backends" key
    cfg1 = {"backends": {"ollama": {"models": ["m1"]}}}
    assert get_backends_config(cfg1) == {"ollama": {"models": ["m1"]}}

    # Nested "llm.backends" key
    cfg2 = {"llm": {"backends": {"openai": {"models": ["m2"]}}}}
    assert get_backends_config(cfg2) == {"openai": {"models": ["m2"]}}


def test_openrouter_reasoning_spec_lowest_effort():
    from src.core.openrouter_models import OpenRouterReasoningSpec

    spec = OpenRouterReasoningSpec(
        mandatory=True,
        supported_efforts=["high", "medium", "low"],
        default_effort="medium",
    )
    assert spec.get_lowest_effort() == "low"

    empty_spec = OpenRouterReasoningSpec(
        mandatory=True,
        supported_efforts=[],
        default_effort="minimal",
    )
    assert empty_spec.get_lowest_effort() == "minimal"


def test_find_openrouter_model_normalization():
    from src.core.openrouter_models import find_openrouter_model

    # Match via fallback default models with openrouter/ prefix and :latest suffix
    m1 = find_openrouter_model("openrouter/z-ai/glm-5.3-flash:latest")
    assert m1 is not None
    assert m1.id == "z-ai/glm-5.3-flash"

    m2 = find_openrouter_model("z-ai/glm-5.3-flash")
    assert m2 is not None
    assert m2.id == "z-ai/glm-5.3-flash"


def test_apply_model_selection_mandatory_reasoning_guard():
    from src.core.config import apply_model_selection
    from src.core.openrouter_models import OpenRouterModel, OpenRouterReasoningSpec

    mock_mand = OpenRouterModel(
        id="stepfun/step-5-preview",
        name="Step-5 Preview",
        reasoning=OpenRouterReasoningSpec(
            mandatory=True,
            supported_efforts=["high", "medium", "low"],
            default_effort="medium",
        ),
    )

    with patch("src.core.openrouter_models.find_openrouter_model", return_value=mock_mand):
        cfg: dict[str, Any] = {"citrine_model": "old-model"}
        # Attempting to turn reasoning "off" on a mandatory model should preserve thinking=True
        # and fallback to default or lowest effort
        cfg = apply_model_selection(cfg, model="stepfun/step-5-preview", reasoning_effort="off")
        assert cfg["enable_model_thinking"] is True
        assert cfg["reasoning_effort"] == "medium"

