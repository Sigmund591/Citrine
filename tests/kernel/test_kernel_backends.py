# Citrine v0.3.0
# tests/kernel/test_kernel_backends.py
# Purpose: Verify KernelAdapter active_backend, backends configuration hierarchy,
#          and LiteLLM kwargs preparation across all supported providers.

from unittest.mock import patch

import pytest

from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter


def test_kernel_adapter_active_backend_resolution():
    """Verify active_backend takes precedence over legacy backend key."""
    raw_cfg = {
        "kernel": {
            "active_backend": "openrouter",
            "backend": "ollama",
            "backends": {
                "openrouter": {"models": ["anthropic/claude-3.7-sonnet"]},
                "ollama": {"models": ["qwen3.5_9b_citrine:latest"]},
            },
        }
    }
    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=raw_cfg):
        kernel = KernelAdapter()
        assert kernel.backend == "openrouter"


def test_kernel_adapter_legacy_backend_fallback():
    """Verify legacy backend key works if active_backend is missing."""
    raw_cfg = {
        "kernel": {
            "backend": "gemini",
        }
    }
    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=raw_cfg):
        kernel = KernelAdapter()
        assert kernel.backend == "gemini"


def test_kernel_adapter_set_backend_dynamic_switching():
    """Verify set_backend dynamically switches backend and base_url."""
    raw_cfg = {
        "kernel": {
            "active_backend": "ollama",
            "backends": {
                "ollama": {"base_url": "http://127.0.0.1:11434", "models": ["m1"]},
                "llamacpp": {"base_url": "http://127.0.0.1:8080/v1", "models": ["m2"]},
                "openai": {"base_url": "https://custom-openai.com/v1", "models": ["m3"]},
            },
        }
    }
    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=raw_cfg):
        kernel = KernelAdapter()
        assert kernel.backend == "ollama"
        assert kernel.base_url == "http://127.0.0.1:11434"

        # Switch to llamacpp
        kernel.set_backend("llamacpp")
        assert kernel.backend == "llamacpp"
        assert kernel.base_url == "http://127.0.0.1:8080/v1"

        # Switch to openai
        kernel.set_backend("openai")
        assert kernel.backend == "openai"
        assert kernel.base_url == "https://custom-openai.com/v1"


def test_prepare_kwargs_across_providers():
    """Verify _prepare_litellm_kwargs shapes arguments accurately for each provider."""
    raw_cfg = {
        "kernel": {
            "active_backend": "ollama",
            "enable_model_thinking": True,
            "backends": {
                "ollama": {"num_keep": 4096, "models": ["test-ollama"]},
                "openrouter": {"models": ["anthropic/claude-3.7-sonnet"]},
                "gemini": {"models": ["gemini-2.5-pro"]},
                "openai": {"models": ["gpt-4o"]},
                "llamacpp": {"cache_prompt": True, "models": ["local-gguf"]},
            },
        }
    }
    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=raw_cfg):
        kernel = KernelAdapter()

        # 1. Ollama
        req_ollama = KernelRequest(
            model="test-ollama",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=2048,
            context_window=8192,
        )
        kwargs, _ = kernel._prepare_litellm_kwargs(req_ollama)
        assert kwargs["model"] == "ollama_chat/test-ollama"
        assert kwargs["api_base"] == "http://127.0.0.1:11434"
        assert kwargs["num_keep"] == 4096
        assert kwargs["think"] is True

        # 2. OpenRouter
        kernel.set_backend("openrouter")
        req_openrouter = KernelRequest(
            model="anthropic/claude-3.7-sonnet",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=4096,
            context_window=200000,
        )
        kwargs, _ = kernel._prepare_litellm_kwargs(req_openrouter)
        assert kwargs["model"] == "openrouter/anthropic/claude-3.7-sonnet"
        assert "api_base" not in kwargs
        assert kwargs["include_reasoning"] is True

        # 3. Gemini
        kernel.set_backend("gemini")
        req_gemini = KernelRequest(
            model="gemini-2.5-pro",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=False,
            temperature=0.2,
            max_output_tokens=4096,
            context_window=1000000,
        )
        kwargs, _ = kernel._prepare_litellm_kwargs(req_gemini)
        assert kwargs["model"] == "gemini/gemini-2.5-pro"
        assert "api_base" not in kwargs

        # 4. OpenAI
        kernel.set_backend("openai")
        req_openai = KernelRequest(
            model="gpt-4o",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=False,
            temperature=0.7,
            max_output_tokens=4096,
            context_window=128000,
        )
        kwargs, _ = kernel._prepare_litellm_kwargs(req_openai)
        assert kwargs["model"] == "gpt-4o"
        assert "api_key" in kwargs

        # 5. llama.cpp
        kernel.set_backend("llamacpp")
        req_llama = KernelRequest(
            model="custom-model",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=2048,
            context_window=32768,
        )
        kwargs, _ = kernel._prepare_litellm_kwargs(req_llama)
        assert kwargs["model"] == "openai/custom-model"
        assert kwargs["api_base"] == "http://127.0.0.1:8080/v1"
        assert kwargs["extra_body"]["cache_prompt"] is True
        assert kwargs["extra_body"]["think"] is True


@pytest.mark.asyncio
async def test_kernel_adapter_generate_stream_captures_finish_reason():
    """Verify KernelAdapter.generate_stream extracts finish_reason and yields it in telemetry."""
    from unittest.mock import AsyncMock, MagicMock

    kernel = KernelAdapter()
    req = KernelRequest(
        model="qwen3.5_9b_citrine:latest",
        messages=[{"role": "user", "content": "hello"}],
        max_output_tokens=100,
        context_window=2000,
    )

    # Mock chunk generator
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock(delta=MagicMock(content="Hello", reasoning_content=None, tool_calls=None), finish_reason=None)]
    chunk1.usage = None

    chunk2 = MagicMock()
    chunk2.choices = [MagicMock(delta=MagicMock(content="", reasoning_content=None, tool_calls=None), finish_reason="length")]
    chunk2.usage = MagicMock(completion_tokens=25)

    async def fake_stream():
        yield chunk1
        yield chunk2

    with patch("litellm.acompletion", new=AsyncMock(return_value=fake_stream())):
        events = [item async for item in kernel.generate_stream(req)]

        # The final item must be the telemetry dictionary
        telemetry = events[-1]
        assert isinstance(telemetry, dict)
        assert telemetry.get("finish_reason") == "length"
        assert telemetry.get("completion_tokens") == 25
