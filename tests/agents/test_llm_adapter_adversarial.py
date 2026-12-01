# Citrine
# tests/agents/test_llm_adapter_adversarial.py
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.llm_adapter import LLMAdapter
from src.core.schemas import LLMRequest


@pytest.fixture
def llm_adapter():
    with patch("src.agents.llm_adapter.citrine_config.raw", return_value={"llm": {"backend": "litellm"}}):
        return LLMAdapter()

@pytest.mark.asyncio
async def test_generate_stream_abrupt_disconnect(llm_adapter):
    """Simulate a network drop mid-stream (e.g. chunked transfer encoding error)."""
    request = LLMRequest(model="test", messages=[{"role": "user", "content": "hi"}], temperature=0, max_output_tokens=100, context_window=4096)
    
    async def mock_acompletion(*args, **kwargs):
        async def fake_stream():
            yield MagicMock(choices=[MagicMock(delta=MagicMock(content="chunk 1", tool_calls=None, reasoning_content=None, thinking=None))])
            await asyncio.sleep(0)
            raise ConnectionError("Remote end closed connection without response")
        return fake_stream()

    with patch("src.agents.llm_adapter.litellm.acompletion", new=mock_acompletion):
        stream_gen = llm_adapter.generate_stream(request)
        chunks = []
        with pytest.raises(Exception, match="LiteLLM Transport Failure: Remote end closed connection without response"):
            async for chunk in stream_gen:
                chunks.append(chunk)  # noqa: PERF401
        
        assert len(chunks) in (1, 2)
        assert chunks[-1][0] == "agent"
        assert chunks[-1][1] == "chunk 1"

@pytest.mark.asyncio
async def test_malformed_tool_call_stream(llm_adapter):
    """Fuzzing tool call chunk construction with missing IDs and functions."""
    request = LLMRequest(model="test", messages=[{"role": "user", "content": "hi"}], temperature=0, max_output_tokens=100, context_window=4096)
    
    async def mock_acompletion(*args, **kwargs):
        async def fake_stream():
            # First chunk: tool call without ID or function
            tc1 = MagicMock(index=0)
            del tc1.id
            del tc1.function
            yield MagicMock(choices=[MagicMock(delta=MagicMock(tool_calls=[tc1], content=None, reasoning_content=None, thinking=None))])
            
            # Second chunk: function name appears
            tc2 = MagicMock(index=0)
            del tc2.id
            tc2.function = MagicMock(name="my_tool", arguments="")
            # Fix Mock += behavior by explicitly making it a property that returns a string
            type(tc2.function).name = "my_tool"
            type(tc2.function).arguments = ""
            yield MagicMock(choices=[MagicMock(delta=MagicMock(tool_calls=[tc2], content=None, reasoning_content=None, thinking=None))])
            
            # Third chunk: arguments
            tc3 = MagicMock(index=0)
            del tc3.id
            tc3.function = MagicMock(name="", arguments="{\"x\": 1}")
            type(tc3.function).name = ""
            type(tc3.function).arguments = "{\"x\": 1}"
            yield MagicMock(choices=[MagicMock(delta=MagicMock(tool_calls=[tc3], content=None, reasoning_content=None, thinking=None))])
        return fake_stream()

    with patch("src.agents.llm_adapter.litellm.acompletion", new=mock_acompletion):
        stream_gen = llm_adapter.generate_stream(request)
        final_chunk = None
        async for chunk in stream_gen:
            if isinstance(chunk, dict) and "tool_calls" in chunk:
                final_chunk = chunk
        
        assert final_chunk is not None
        assert final_chunk["tool_calls"] is not None
        assert len(final_chunk["tool_calls"]) == 1
        tc = final_chunk["tool_calls"][0]
        assert tc["id"] == "call_0"
        assert tc["function"]["name"] == "my_tool"
        assert tc["function"]["arguments"] == "{\"x\": 1}"

@pytest.mark.asyncio
async def test_huge_context_token_counter_crash(llm_adapter):
    """Test resilience when litellm.token_counter raises an exception due to unsupported model/huge context."""
    request = LLMRequest(model="unknown_model_123", messages=[{"role": "user", "content": "A" * 100000}], temperature=0, max_output_tokens=100, context_window=4096)

    async def fake_stream():
        yield MagicMock(
            choices=[
                MagicMock(
                    delta=MagicMock(
                        content="ok",
                        tool_calls=None,
                        reasoning_content=None,
                        thinking=None,
                    )
                )
            ],
            usage=None,
        )

    with (
        patch("src.agents.llm_adapter.litellm.token_counter", side_effect=Exception("Model not found"), create=True),
        patch("src.agents.llm_adapter.litellm.get_max_tokens", side_effect=Exception("Model not found")),
        patch("src.agents.llm_adapter.litellm.acompletion", new_callable=AsyncMock) as mock_acompletion,
    ):
        mock_acompletion.return_value = fake_stream()

        items = [item async for item in llm_adapter.generate_stream(request)]
        agent_chunks = [item[1] for item in items if isinstance(item, tuple) and item[0] == "agent"]
        telemetry = next(item for item in items if isinstance(item, dict))
        assert "".join(agent_chunks) == "ok"
        assert telemetry["prompt_tokens"] > 100
        assert telemetry["context_limit"] == 4096


@pytest.mark.asyncio
async def test_generate_stream_none_tool_name_and_id_deltas_and_single_chunk_tps(llm_adapter):
    """Handle LiteLLM delta objects whose .id / .function.name attributes exist as None."""
    from litellm.types.utils import (
        ChatCompletionDeltaToolCall,
        Delta,
        Function,
        ModelResponseStream,
        StreamingChoices,
    )

    request = LLMRequest(
        model="test",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0,
        max_output_tokens=100,
        context_window=4096,
    )

    # Part A: Chunk 1 has id=None, Function(name=None, arguments=""); Chunk 2 supplies real id & name
    async def split_delta_stream():
        c1 = ModelResponseStream(
            choices=[
                StreamingChoices(
                    index=0,
                    delta=Delta(
                        tool_calls=[
                            ChatCompletionDeltaToolCall(
                                index=0,
                                id=None,
                                type="function",
                                function=Function(name=None, arguments=""),
                            )
                        ]
                    ),
                )
            ]
        )
        c2 = ModelResponseStream(
            choices=[
                StreamingChoices(
                    index=0,
                    delta=Delta(
                        tool_calls=[
                            ChatCompletionDeltaToolCall(
                                index=0,
                                id="call_real_1",
                                type="function",
                                function=Function(name="read_file", arguments='{"path":"a.py"}'),
                            )
                        ]
                    ),
                    finish_reason="tool_calls",
                )
            ]
        )
        yield c1
        await asyncio.sleep(0.01)
        yield c2

    with patch("src.agents.llm_adapter.litellm.acompletion", new=AsyncMock(return_value=split_delta_stream())):
        items = [item async for item in llm_adapter.generate_stream(request)]
        telemetry_a = next(item for item in items if isinstance(item, dict))

    assert telemetry_a["tool_calls"] is not None
    assert len(telemetry_a["tool_calls"]) == 1
    tc_a = telemetry_a["tool_calls"][0]
    assert tc_a["id"] == "call_real_1"
    assert tc_a["function"]["name"] == "read_file"
    assert tc_a["function"]["arguments"] == '{"path":"a.py"}'

    # Part B: Single-chunk tool call with id=None, 200-char arguments, usage=None
    async def single_chunk_stream():
        await asyncio.sleep(0.01)
        yield ModelResponseStream(
            choices=[
                StreamingChoices(
                    index=0,
                    delta=Delta(
                        tool_calls=[
                            ChatCompletionDeltaToolCall(
                                index=0,
                                id=None,
                                type="function",
                                function=Function(
                                    name="write_file",
                                    arguments='{"path":"b.py","content":"' + "x" * 200 + '"}',
                                ),
                            )
                        ]
                    ),
                    finish_reason="tool_calls",
                )
            ],
            usage=None,
        )

    with patch("src.agents.llm_adapter.litellm.acompletion", new=AsyncMock(return_value=single_chunk_stream())):
        items = [item async for item in llm_adapter.generate_stream(request)]
        telemetry_b = next(item for item in items if isinstance(item, dict))

    assert telemetry_b["tool_calls"] is not None
    assert telemetry_b["tool_calls"][0]["id"] == "call_0"
    assert telemetry_b["completion_tokens"] > 0
    assert telemetry_b["tps"] > 0.0

