# Citrine v0.5.0
# tests/kernel/test_kernel_adapter_adversarial.py
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter


@pytest.fixture
def kernel_adapter():
    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value={"kernel": {"backend": "litellm"}}):
        return KernelAdapter()

@pytest.mark.asyncio
async def test_generate_stream_abrupt_disconnect(kernel_adapter):
    """Simulate a network drop mid-stream (e.g. chunked transfer encoding error)."""
    request = KernelRequest(model="test", messages=[{"role": "user", "content": "hi"}], temperature=0, max_output_tokens=100, context_window=4096)
    
    async def mock_acompletion(*args, **kwargs):
        async def fake_stream():
            yield MagicMock(choices=[MagicMock(delta=MagicMock(content="chunk 1", tool_calls=None, reasoning_content=None, thinking=None))])
            await asyncio.sleep(0)
            raise ConnectionError("Remote end closed connection without response")
        return fake_stream()

    with patch("src.kernel.kernel_adapter.litellm.acompletion", new=mock_acompletion):
        stream_gen = kernel_adapter.generate_stream(request)
        chunks = []
        with pytest.raises(Exception, match="LiteLLM Transport Failure: Remote end closed connection without response"):
            async for chunk in stream_gen:
                chunks.append(chunk)  # noqa: PERF401
        
        assert len(chunks) in (1, 2)
        assert chunks[-1][0] == "agent"
        assert chunks[-1][1] == "chunk 1"

@pytest.mark.asyncio
async def test_malformed_tool_call_stream(kernel_adapter):
    """Fuzzing tool call chunk construction with missing IDs and functions."""
    request = KernelRequest(model="test", messages=[{"role": "user", "content": "hi"}], temperature=0, max_output_tokens=100, context_window=4096)
    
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

    with patch("src.kernel.kernel_adapter.litellm.acompletion", new=mock_acompletion):
        stream_gen = kernel_adapter.generate_stream(request)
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
async def test_huge_context_token_counter_crash(kernel_adapter):
    """Test resilience when litellm.token_counter raises an exception due to unsupported model/huge context."""
    request = KernelRequest(model="unknown_model_123", messages=[{"role": "user", "content": "A" * 100000}], temperature=0, max_output_tokens=100, context_window=4096)
    
    # generate doesn't crash, it uses len(str(messages)) / 4
    with patch("src.kernel.kernel_adapter.litellm.token_counter", side_effect=Exception("Model not found")), \
         patch("src.kernel.kernel_adapter.litellm.get_max_tokens", side_effect=Exception("Model not found")), \
         patch("src.kernel.kernel_adapter.litellm.acompletion", new_callable=AsyncMock) as mock_acompletion:
         
         mock_response = MagicMock(choices=[MagicMock(message=MagicMock(content="ok", tool_calls=None))])
         mock_response.usage = None
         mock_acompletion.return_value = mock_response
         
         response = await kernel_adapter.generate(request)
         assert response.text == "ok"
         # Should fall back to string length heuristic
         assert response.prompt_tokens > 100
         assert response.context_limit == 4096 # fallback
