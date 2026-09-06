# Citrine v0.3.0
# tests/agents/test_streaming.py
# Purpose: Unit tests for StreamHandler lifecycle and direct AgentUIBridge interactions.

import pytest
from unittest.mock import AsyncMock, MagicMock
from src.agents.streaming import StreamHandler
from src.core.schemas import KernelRequest


@pytest.mark.asyncio
async def test_stream_handler_dispatches_to_ui():
    kernel = MagicMock()
    ui = MagicMock()

    async def fake_stream(_req):
        yield ("thinking", "Thinking deep thoughts...")
        yield ("agent", "Hello world!")
        yield {"tool_calls": []}

    kernel.generate_stream = fake_stream

    tts_spoken = []
    handler = StreamHandler(
        kernel=kernel,
        ui=ui,
        citrine_model="test-model",
        context_window=4096,
        on_tts_speak=lambda text: tts_spoken.append(text),
        stream_flush_ms=0,
    )

    request = KernelRequest(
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
    assert "Hello world!" in raw_buffer
    assert thinking == "Thinking deep thoughts..."
    assert agent_text == "Hello world!"
    assert "Hello world!" in tts_spoken
