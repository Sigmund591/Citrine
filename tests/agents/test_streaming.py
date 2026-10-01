# Citrine v0.5.0
# tests/agents/test_streaming.py
# Purpose: Unit tests for StreamHandler lifecycle and direct AgentUIBridge interactions.

from unittest.mock import MagicMock

import pytest

from src.agents.streaming import StreamHandler
from src.core.schemas import LLMRequest


@pytest.mark.asyncio
async def test_stream_handler_dispatches_to_ui():
    llm = MagicMock()
    ui = MagicMock()

    async def fake_stream(_req):
        yield ("thinking", "Thinking deep thoughts...")
        yield ("agent", "Hello world!")
        yield {"tool_calls": []}

    llm.generate_stream = fake_stream

    tts_spoken = []
    handler = StreamHandler(
        llm=llm,
        ui=ui,
        citrine_model="test-model",
        context_window=4096,
        on_tts_speak=lambda text: tts_spoken.append(text),
        stream_flush_ms=0,
    )

    request = LLMRequest(
        messages=[{"role": "user", "content": "Hi"}],
        model="test-model",
        max_output_tokens=100,
        context_window=4096,
    )

    raw_buffer, telemetry, tool_calls, thinking, agent_text = await handler.stream_response(request)

    # 1. UI receives appropriate begin, chunk, and finalize calls
    assert ui.stream_begin.call_count >= 2
    assert ui.stream_chunk.call_count >= 2
    assert ui.stream_finalize.call_count >= 2

    # 2. Status was updated
    ui.update_status.assert_any_call(state="Thinking")
    ui.update_status.assert_any_call(state="Generating")

    # 3. Buffer aggregation is intact
    assert "<think>\nThinking deep thoughts..." in raw_buffer
    assert "</think>" in raw_buffer
    assert "Hello world!" in raw_buffer
    assert thinking == "Thinking deep thoughts..."
    assert agent_text == "Hello world!"
    assert "Hello world!" in tts_spoken


@pytest.mark.asyncio
async def test_stream_handler_handles_ollama_tool_call_syntax_error_accurately():
    llm = MagicMock()
    ui = MagicMock()

    async def failing_stream(_req):
        raise Exception(
            "LiteLLM Transport Failure: litellm.APIConnectionError: Ollama_chatException - "
            "KeyError: 'message', Got unexpected response from Ollama: {'error': "
            "'llama-server returned invalid tool call arguments for \"final_answer\": unexpected end of JSON input'}"
        )
        yield {}  # Make it an async generator

    llm.generate_stream = failing_stream

    handler = StreamHandler(
        llm=llm,
        ui=ui,
        citrine_model="test-model",
        context_window=4096,
        on_tts_speak=lambda text: None,
        stream_flush_ms=0,
    )

    request = LLMRequest(
        messages=[{"role": "user", "content": "Hi"}],
        model="test-model",
        max_output_tokens=100,
        context_window=4096,
    )

    _raw_buffer, _telemetry, tool_calls, _thinking, _agent_text = await handler.stream_response(request)

    assert tool_calls is not None
    assert len(tool_calls) == 1
    tc = tool_calls[0]
    func_name = tc.get("function", {}).get("name")
    assert func_name == "final_answer", f"Expected 'final_answer', got '{func_name}'"
    citrine_err = tc.get("_citrine_error", "")
    assert "malformed XML" not in citrine_err
    assert "JSON" in citrine_err or "arguments" in citrine_err


@pytest.mark.asyncio
async def test_stream_handler_live_tps_counts_tokens_not_chunks():
    """Regression (OpenRouter tok/s): the live gauge must estimate tokens from
    streamed text, not count SSE deltas. OpenRouter batches many tokens per
    delta, so chunk-counting under-reports the rate by ~2 orders of magnitude.

    Old code:  tps = chunks / elapsed  ≈ 2 / 0.05 = ~40
    New code:  tps = est_tokens / elapsed ≈ 2000 / 0.05 = ~40000
    """
    import asyncio

    llm = MagicMock()
    ui = MagicMock()

    fat = "plain prose sentence that keeps going on and on. " * 40  # ~1000 est tokens

    async def fake_stream(_req):
        yield ("agent", fat)
        await asyncio.sleep(0.05)
        yield ("agent", fat)
        await asyncio.sleep(0.05)
        yield {"tool_calls": []}

    llm.generate_stream = fake_stream

    handler = StreamHandler(
        llm=llm,
        ui=ui,
        citrine_model="test-model",
        context_window=4096,
        stream_flush_ms=0,
        stream_telemetry_interval=1,
    )

    request = LLMRequest(
        messages=[{"role": "user", "content": "Hi"}],
        model="test-model",
        max_output_tokens=100,
        context_window=4096,
    )

    await handler.stream_response(request)

    tps_values = [
        call.kwargs.get("tps")
        for call in ui.update_status.call_args_list
        if call.kwargs.get("tps") is not None
    ]
    assert tps_values, "live tps updates must be emitted during the stream"
    # Final update: ~2000 estimated tokens over ~0.1s elapsed.
    # Chunk-based counting (old bug) would report 2 chunks / 0.1s = ~20.
    assert tps_values[-1] > 1000, (
        f"final tps {tps_values[-1]} is chunk-scale, not token-scale"
    )

