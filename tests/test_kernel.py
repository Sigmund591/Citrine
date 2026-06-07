# Citrine v0.0.9
# tests/test_kernel.py
# Version: 1
# Purpose: Live connectivity smoke-check for KernelAdapter. Auto-skipped when Ollama is offline.

import sys
import os
import requests
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest


@pytest.fixture(scope="module")
def live_kernel():
    """Skip the whole module when the Ollama backend is unreachable."""
    kernel = KernelAdapter()
    try:
        requests.get(kernel.base_url, timeout=2).raise_for_status()
    except requests.exceptions.RequestException:
        pytest.skip(f"Ollama backend at {kernel.base_url} is unreachable.")
    return kernel


@pytest.mark.llm
@pytest.mark.asyncio
async def test_kernel_returns_non_empty_response(live_kernel):
    """A minimal prompt must come back with a non-empty text field."""
    request = KernelRequest(
        messages=[{"role": "user", "content": "Reply with exactly: Hello World"}],
        model=live_kernel.config.get("model_synthesizer", "gpt-oss:20b"),
        max_output_tokens=1024,
        context_window=2048,
    )
    response = await live_kernel.generate(request)
    assert isinstance(response.text, str)
    assert len(response.text.strip()) > 0


@pytest.mark.llm
@pytest.mark.asyncio
async def test_kernel_token_counts_are_non_negative(live_kernel):
    """Completion token count must be a non-negative integer when reported."""
    request = KernelRequest(
        messages=[{"role": "user", "content": "Say hi."}],
        model=live_kernel.config.get("model_synthesizer", "gpt-oss:20b"),
        max_output_tokens=20,
        context_window=2048,
    )
    response = await live_kernel.generate(request)
    if response.completion_tokens is not None:
        assert response.completion_tokens >= 0


if __name__ == "__main__":
    pytest.main(["-v", __file__])
