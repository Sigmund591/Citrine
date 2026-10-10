# Citrine
# tests/agents/test_llm_adapter_backends.py
# Purpose: Verify LLMAdapter active_backend, backends configuration hierarchy,
#          and LiteLLM kwargs preparation across all supported providers.

from unittest.mock import patch

import pytest

from src.agents.llm_adapter import LLMAdapter
from src.core import config as citrine_config
from src.core.schemas import LLMRequest


def test_llm_adapter_active_backend_resolution():
    """Verify active_backend takes precedence over legacy backend key."""
    raw_cfg = {
        "llm": {
            "active_backend": "openrouter",
            "backend": "ollama",
            "backends": {
                "openrouter": {"models": ["anthropic/claude-3.7-sonnet"]},
                "ollama": {"models": ["qwen3.5_9b_citrine:latest"]},
            },
        }
    }
    with patch("src.agents.llm_adapter.citrine_config.raw", return_value=raw_cfg):
        llm = LLMAdapter()
        assert llm.backend == "openrouter"


def test_llm_adapter_default_backend():
    """Verify default active_backend is ollama when unspecified."""
    raw_cfg = {
        "llm": {}
    }
    with patch("src.agents.llm_adapter.citrine_config.raw", return_value=raw_cfg):
        llm = LLMAdapter()
        assert llm.backend == "ollama"


def test_llm_adapter_set_backend_dynamic_switching():
    """Verify set_backend dynamically switches backend and base_url."""
    raw_cfg = {
        "llm": {
            "active_backend": "ollama",
            "backends": {
                "ollama": {"base_url": "http://127.0.0.1:11434", "models": ["m1"]},
                "llamacpp": {"base_url": "http://127.0.0.1:8080/v1", "models": ["m2"]},
                "openai": {"base_url": "https://custom-openai.com/v1", "models": ["m3"]},
            },
        }
    }
    with patch("src.agents.llm_adapter.citrine_config.raw", return_value=raw_cfg):
        llm = LLMAdapter()
        assert llm.backend == "ollama"
        assert llm.base_url == "http://127.0.0.1:11434"

        # Switch to llamacpp
        llm.set_backend("llamacpp")
        assert llm.backend == "llamacpp"
        assert llm.base_url == "http://127.0.0.1:8080/v1"

        # Switch to openai
        llm.set_backend("openai")
        assert llm.backend == "openai"
        assert llm.base_url == "https://custom-openai.com/v1"


def test_prepare_kwargs_across_providers():
    """Verify _prepare_litellm_kwargs shapes arguments accurately for each provider."""
    raw_cfg = {
        "llm": {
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
    with patch("src.agents.llm_adapter.citrine_config.raw", return_value=raw_cfg):
        llm = LLMAdapter()

        # 1. Ollama
        req_ollama = LLMRequest(
            model="test-ollama",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=2048,
            context_window=8192,
        )
        kwargs, _ = llm._prepare_litellm_kwargs(req_ollama)
        assert kwargs["model"] == "ollama_chat/test-ollama"
        assert kwargs["api_base"] == "http://127.0.0.1:11434"
        assert kwargs["num_keep"] == 4096
        assert kwargs["think"] is True

        # 2. OpenRouter with default thinking
        llm.set_backend("openrouter")
        req_openrouter = LLMRequest(
            model="anthropic/claude-3.7-sonnet",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=4096,
            context_window=200000,
        )
        kwargs, _ = llm._prepare_litellm_kwargs(req_openrouter)
        assert kwargs["model"] == "openrouter/anthropic/claude-3.7-sonnet"
        assert "api_base" not in kwargs
        assert kwargs["include_reasoning"] is True
        assert kwargs["extra_body"]["reasoning"]["exclude"] is False

        # 2b. OpenRouter with custom reasoning effort
        req_or_effort = LLMRequest(
            model="anthropic/claude-3.7-sonnet",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            reasoning_effort="high",
            temperature=0.5,
            max_output_tokens=4096,
            context_window=200000,
        )
        kwargs_effort, _ = llm._prepare_litellm_kwargs(req_or_effort)
        assert kwargs_effort["extra_body"]["reasoning"]["effort"] == "high"

        # 2c. OpenRouter with custom reasoning tokens
        req_or_tokens = LLMRequest(
            model="anthropic/claude-3.7-sonnet",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            reasoning_tokens=4096,
            temperature=0.5,
            max_output_tokens=4096,
            context_window=200000,
        )
        kwargs_tokens, _ = llm._prepare_litellm_kwargs(req_or_tokens)
        assert kwargs_tokens["extra_body"]["reasoning"]["max_tokens"] == 4096

        # 2d. OpenRouter with thinking disabled (stranded recovery lobotomy)
        req_or_lobotomy = LLMRequest(
            model="anthropic/claude-3.7-sonnet",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=False,
            temperature=0.5,
            max_output_tokens=4096,
            context_window=200000,
        )
        kwargs_lobotomy, _ = llm._prepare_litellm_kwargs(req_or_lobotomy)
        assert kwargs_lobotomy["extra_body"]["reasoning"]["effort"] == "none"
        assert kwargs_lobotomy["extra_body"]["reasoning"]["exclude"] is True

        # 2e. OpenRouter with mandatory reasoning on stranded recovery turn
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
        with patch("src.agents.llm_adapter.citrine_config.raw", return_value=raw_cfg), \
             patch("src.core.openrouter_models.find_openrouter_model", return_value=mock_mand):
            req_or_mand = LLMRequest(
                model="stepfun/step-5-preview",
                messages=[{"role": "user", "content": "hi"}],
                enable_thinking=False,
                temperature=0.5,
                max_output_tokens=4096,
                context_window=200000,
            )
            kwargs_mand, _ = llm._prepare_litellm_kwargs(req_or_mand)
            assert kwargs_mand["extra_body"]["reasoning"]["effort"] == "low"
            assert kwargs_mand["extra_body"]["reasoning"]["exclude"] is False

        # 3. Gemini
        llm.set_backend("gemini")
        req_gemini = LLMRequest(
            model="gemini-2.5-pro",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=False,
            temperature=0.2,
            max_output_tokens=4096,
            context_window=1000000,
        )
        kwargs, _ = llm._prepare_litellm_kwargs(req_gemini)
        assert kwargs["model"] == "gemini/gemini-2.5-pro"
        assert "api_base" not in kwargs

        # 4. OpenAI
        llm.set_backend("openai")
        req_openai = LLMRequest(
            model="gpt-4o",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=False,
            reasoning_effort="high",
            temperature=0.7,
            max_output_tokens=4096,
            context_window=128000,
        )
        kwargs, _ = llm._prepare_litellm_kwargs(req_openai)
        assert kwargs["model"] == "gpt-4o"
        assert "api_key" in kwargs
        assert kwargs["reasoning_effort"] == "high"

        # 5. llama.cpp
        llm.set_backend("llamacpp")
        req_llama = LLMRequest(
            model="custom-model",
            messages=[{"role": "user", "content": "hi"}],
            enable_thinking=True,
            temperature=0.5,
            max_output_tokens=2048,
            context_window=32768,
        )
        kwargs, _ = llm._prepare_litellm_kwargs(req_llama)
        assert kwargs["model"] == "openai/custom-model"
        assert kwargs["api_base"] == "http://127.0.0.1:8080/v1"
        assert kwargs["extra_body"]["cache_prompt"] is True
        assert kwargs["extra_body"]["think"] is True


@pytest.mark.asyncio
async def test_llm_adapter_generate_stream_captures_finish_reason():
    """Verify LLMAdapter.generate_stream extracts finish_reason and yields it in telemetry."""
    from unittest.mock import AsyncMock, MagicMock

    llm = LLMAdapter()
    req = LLMRequest(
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
        events = [item async for item in llm.generate_stream(req)]

        # The final item must be the telemetry dictionary
        telemetry = events[-1]
        assert isinstance(telemetry, dict)
        assert telemetry.get("finish_reason") == "length"
        assert telemetry.get("completion_tokens") == 25


@pytest.mark.asyncio
async def test_generate_stream_telemetry_includes_authoritative_tps():
    """Regression (OpenRouter tok/s): the final telemetry dict must carry a
    `tps` computed from real usage tokens / duration, not SSE chunk counts."""
    from unittest.mock import AsyncMock, MagicMock

    llm = LLMAdapter()
    req = LLMRequest(
        model="openrouter/some-model",
        messages=[{"role": "user", "content": "hello"}],
        max_output_tokens=100,
        context_window=2000,
    )

    # OpenRouter-style: few fat chunks, each carrying many tokens.
    fat = "word " * 200  # ~1000 chars per delta
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock(delta=MagicMock(content=fat, reasoning_content=None, thinking=None, reasoning=None, tool_calls=None), finish_reason=None)]
    chunk1.usage = None
    chunk2 = MagicMock()
    chunk2.choices = [MagicMock(delta=MagicMock(content=fat, reasoning_content=None, thinking=None, reasoning=None, tool_calls=None), finish_reason="stop")]
    chunk2.usage = MagicMock(completion_tokens=500)

    async def fake_stream():
        yield chunk1
        yield chunk2

    with patch("litellm.acompletion", new=AsyncMock(return_value=fake_stream())):
        events = [item async for item in llm.generate_stream(req)]

    telemetry = events[-1]
    assert isinstance(telemetry, dict)
    assert "tps" in telemetry, "adapter telemetry must include tps for web UI"
    c_tokens = telemetry.get("completion_tokens")
    dur = telemetry.get("duration")
    tps = telemetry.get("tps")
    assert isinstance(c_tokens, (int, float))
    assert isinstance(dur, (int, float))
    assert isinstance(tps, (int, float))
    assert c_tokens == 500
    assert tps == pytest.approx(c_tokens / dur, rel=1e-3)


@pytest.mark.asyncio
async def test_generate_stream_falls_back_to_estimated_tokens_without_usage():
    """Regression: providers that strip usage chunks must still report
    non-zero completion_tokens (estimated from generated text) so tps is
    token-based instead of collapsing to 0/chunk-based."""
    from unittest.mock import AsyncMock, MagicMock

    llm = LLMAdapter()
    req = LLMRequest(
        model="openrouter/some-model",
        messages=[{"role": "user", "content": "hello"}],
        max_output_tokens=100,
        context_window=2000,
    )

    fat = "plain prose sentence that keeps going on and on. " * 40
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock(delta=MagicMock(content=fat, reasoning_content=None, thinking=None, reasoning=None, tool_calls=None), finish_reason="stop")]
    chunk1.usage = None

    async def fake_stream():
        import asyncio

        yield chunk1
        await asyncio.sleep(0.01)
        yield chunk1

    with patch("litellm.acompletion", new=AsyncMock(return_value=fake_stream())):
        events = [item async for item in llm.generate_stream(req)]

    telemetry = events[-1]
    assert isinstance(telemetry, dict)
    c_tokens = telemetry.get("completion_tokens")
    tps = telemetry.get("tps")
    assert isinstance(c_tokens, (int, float)) and c_tokens > 0, (
        "usage-less streams must estimate output tokens, not report 0"
    )
    assert isinstance(tps, (int, float)) and tps > 0


@pytest.mark.asyncio
async def test_generate_stream_buffered_burst_telemetry():
    """Verify that when native tool calls or pre-buffered tokens arrive in a rapid socket burst,
    LLMAdapter detects the burst and calculates TPS based on total request duration,
    preventing 20,000+ tok/s network socket read artifacts.
    """
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    llm = LLMAdapter()
    req = LLMRequest(
        model="google/gemini-3.8-flash",
        messages=[{"role": "user", "content": "analyze workspace"}],
        max_output_tokens=2000,
        context_window=200000,
    )

    # Simulate a 1,200 token response delivered in 2 rapid chunks over 2ms after upstream work
    chunk1 = MagicMock()
    chunk1.choices = [
        MagicMock(
            delta=MagicMock(
                content=None,
                reasoning_content=None,
                thinking=None,
                reasoning=None,
                tool_calls=[
                    MagicMock(
                        index=0,
                        id="call_burst",
                        function=MagicMock(
                            name="final_answer",
                            arguments='{"content": "' + ("summary " * 300) + '"}',
                        ),
                    )
                ],
            ),
            finish_reason=None,
        )
    ]
    type(chunk1.choices[0].delta.tool_calls[0].function).name = "final_answer"
    type(chunk1.choices[0].delta.tool_calls[0].function).arguments = (
        '{"content": "' + ("summary " * 300) + '"}'
    )
    chunk1.usage = MagicMock(completion_tokens=1200)

    chunk2 = MagicMock()
    chunk2.choices = [MagicMock(delta=MagicMock(content=None, tool_calls=None, reasoning_content=None, thinking=None), finish_reason="stop")]
    chunk2.usage = MagicMock(completion_tokens=1200)

    async def burst_stream():
        # Upstream generation simulated delay before first chunk arrives
        await asyncio.sleep(0.08)
        yield chunk1
        await asyncio.sleep(0.001)
        yield chunk2

    with patch("litellm.acompletion", new=AsyncMock(return_value=burst_stream())):
        events = [item async for item in llm.generate_stream(req)]

    telemetry = events[-1]
    assert isinstance(telemetry, dict)
    c_tokens = telemetry.get("completion_tokens")
    stream_dur = telemetry.get("stream_duration")
    total_dur = telemetry.get("total_duration")
    dur = telemetry.get("duration")
    tps = telemetry.get("tps")
    assert isinstance(c_tokens, (int, float)) and c_tokens == 1200
    assert isinstance(stream_dur, (int, float))
    assert isinstance(total_dur, (int, float))
    assert isinstance(dur, (int, float))
    assert isinstance(tps, (int, float))

    # Socket drain was ~1ms, but total_duration was ~80ms+
    assert stream_dur < 0.05
    assert total_dur >= 0.07
    # Telemetry duration must match total_duration (not the 1ms socket drain)
    assert dur == total_dur
    # TPS must be bounded to real round-trip (~1200 / 0.08s ≈ 15,000 max, but strictly < 20,000)
    assert tps < 20000
    assert tps == pytest.approx(1200 / total_dur, rel=1e-3)


def test_llm_request_schema_defaults_and_backend_override():
    """LLMRequest must default context_window and max_output_tokens, and allow per-request backend override."""
    req = LLMRequest(model="test-model", messages=[{"role": "user", "content": "hi"}])
    assert req.context_window == citrine_config.DEFAULT_CONTEXT_WINDOW
    assert req.max_output_tokens == citrine_config.DEFAULT_MAX_OUTPUT_TOKENS
    assert req.backend is None

    # Verify per-request backend override in LLMAdapter._prepare_litellm_kwargs
    llm = LLMAdapter()
    llm.set_backend("ollama")

    req_override = LLMRequest(
        model="anthropic/claude-3.5-haiku",
        messages=[{"role": "user", "content": "hi"}],
        backend="openrouter",
    )
    kwargs, _ = llm._prepare_litellm_kwargs(req_override)
    assert kwargs["model"] == "openrouter/anthropic/claude-3.5-haiku"
    assert "api_base" not in kwargs

