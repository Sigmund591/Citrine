# Citrine v0.3.0
# tests/kernel/test_kernel_adapter_retries.py
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import litellm

from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest


@pytest.fixture
def kernel_adapter():
    with patch(
        "src.kernel.kernel_adapter.citrine_config.raw",
        return_value={
            "kernel": {
                "backend": "openrouter",
                "max_retries": 3,
                "retry_delay": 2.0,
            }
        },
    ):
        return KernelAdapter()


@pytest.fixture
def sample_request():
    return KernelRequest(
        model="google/gemini-3.8-flash",
        messages=[{"role": "user", "content": "Hello"}],
        temperature=0.2,
        max_output_tokens=100,
        context_window=4096,
    )


@pytest.mark.asyncio
async def test_generate_stream_retries_on_rate_limit_with_retry_after(
    kernel_adapter, sample_request
):
    """Test 1: Mock LiteLLM raising RateLimitError with Retry-After on 1st call and succeeding on 2nd."""
    rate_err = litellm.RateLimitError(
        message="Rate limit reached",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )
    rate_err.headers = {"Retry-After": "1"}

    call_count = 0

    async def mock_acompletion(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise rate_err

        async def fake_stream():
            yield MagicMock(
                choices=[
                    MagicMock(
                        delta=MagicMock(
                            content="Chunk 1",
                            tool_calls=None,
                            reasoning_content=None,
                            thinking=None,
                        )
                    )
                ],
                usage=None,
            )
            yield MagicMock(
                choices=[],
                usage=MagicMock(completion_tokens=10),
            )

        return fake_stream()

    with (
        patch("src.kernel.kernel_adapter.litellm.acompletion", new=mock_acompletion),
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        chunks = []
        async for chunk in kernel_adapter.generate_stream(sample_request):
            chunks.append(chunk)

        assert call_count == 2
        mock_sleep.assert_awaited_once_with(1.0)

        # Check emitted chunks
        agent_chunks = [c for c in chunks if isinstance(c, tuple) and c[0] == "agent"]
        assert len(agent_chunks) == 1
        assert agent_chunks[0][1] == "Chunk 1"

        telemetry = [c for c in chunks if isinstance(c, dict)]
        assert len(telemetry) == 1
        assert telemetry[0]["completion_tokens"] == 10


@pytest.mark.asyncio
async def test_generate_retries_on_connection_error(kernel_adapter, sample_request):
    """Test 2: Mock connection error then success in generate()."""
    conn_err = litellm.APIConnectionError(
        message="Connection reset by peer",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    mock_resp = MagicMock(
        choices=[MagicMock(message=MagicMock(content="Success response", tool_calls=None))],
        usage=MagicMock(prompt_tokens=15, completion_tokens=8),
    )

    call_count = 0

    async def mock_acompletion(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise conn_err
        return mock_resp

    with (
        patch("src.kernel.kernel_adapter.litellm.acompletion", new=mock_acompletion),
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        response = await kernel_adapter.generate(sample_request)

        assert call_count == 2
        mock_sleep.assert_awaited_once_with(2.0)  # attempt 0 exponential backoff = 2.0 * (2^0)
        assert response.text == "Success response"
        assert response.prompt_tokens == 15
        assert response.completion_tokens == 8


@pytest.mark.asyncio
async def test_generate_fails_immediately_on_auth_error(kernel_adapter, sample_request):
    """Test 3: Mock AuthenticationError and verify it fails on attempt 0 without retrying."""
    auth_err = litellm.AuthenticationError(
        message="Invalid API Key provided",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    with (
        patch("src.kernel.kernel_adapter.litellm.acompletion", side_effect=auth_err) as mock_acompletion,
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        with pytest.raises(Exception, match=r"LiteLLM Transport Failure: .*Invalid API Key provided"):
            await kernel_adapter.generate(sample_request)

        assert mock_acompletion.call_count == 1
        mock_sleep.assert_not_called()


@pytest.mark.asyncio
async def test_generate_stream_exhausts_retries(kernel_adapter, sample_request):
    """Test 4: Mock continuous RateLimitError and verify LiteLLM Transport Failure is raised after max_retries."""
    rate_err = litellm.RateLimitError(
        message="Rate limit exceeded",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    with (
        patch("src.kernel.kernel_adapter.litellm.acompletion", side_effect=rate_err) as mock_acompletion,
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        with pytest.raises(Exception, match=r"LiteLLM Transport Failure: .*Rate limit exceeded"):
            async for _ in kernel_adapter.generate_stream(sample_request):
                pass

        # max_retries = 3 -> total 4 calls (attempt 0, 1, 2, 3)
        assert mock_acompletion.call_count == 4
        assert mock_sleep.await_count == 3


class MockTransportError(Exception):
    """Custom exception simulating transport errors with optional HTTP headers and response."""

    def __init__(self, message="Rate limited", headers=None, response=None):
        super().__init__(message)
        self.headers = headers
        self.response = response


def test_extract_retry_delay(kernel_adapter):
    """Verify adaptive delay extraction across headers, JSON payloads, and exponential fallbacks."""
    # 1. From error.headers
    err1 = MockTransportError("Rate limited", headers={"Retry-After": "4.5"})
    assert kernel_adapter._extract_retry_delay(err1, attempt=0) == 4.5

    # 2. From error.response.headers (case-insensitive)
    err2 = MockTransportError(
        "Rate limited", response=MagicMock(headers={"retry-after": "7"})
    )
    assert kernel_adapter._extract_retry_delay(err2, attempt=0) == 7.0

    # 3. From error message payload (OpenRouter admission control regex)
    err3 = Exception('OpenRouter: {"error": "Admission control", "metadata": {"retry_after": 10}}')
    assert kernel_adapter._extract_retry_delay(err3, attempt=0) == 10.0

    err3b = Exception('Upstream error "Retry-After": 15')
    assert kernel_adapter._extract_retry_delay(err3b, attempt=0) == 15.0

    # 4. Exponential backoff fallback: 2.0 * (2^attempt)
    err4 = Exception("Plain error")
    assert kernel_adapter._extract_retry_delay(err4, attempt=0) == 2.0
    assert kernel_adapter._extract_retry_delay(err4, attempt=1) == 4.0
    assert kernel_adapter._extract_retry_delay(err4, attempt=2) == 8.0

    # 5. Cap at 30 seconds
    err5 = MockTransportError("Rate limited", headers={"Retry-After": "120"})
    assert kernel_adapter._extract_retry_delay(err5, attempt=0) == 30.0

    assert kernel_adapter._extract_retry_delay(err4, attempt=6) == 30.0


def test_is_retryable_error(kernel_adapter):
    """Verify classification of transient vs non-transient errors."""
    rate_err = litellm.RateLimitError(message="429", model="m", llm_provider="p")
    conn_err = litellm.APIConnectionError(message="conn", model="m", llm_provider="p")
    timeout_err = litellm.Timeout(message="timeout", model="m", llm_provider="p")
    auth_err = litellm.AuthenticationError(message="auth", model="m", llm_provider="p")
    bad_req_err = litellm.BadRequestError(message="bad req", model="m", llm_provider="p")

    class Status429Exception(Exception):
        status_code = 429

    assert kernel_adapter._is_retryable_error(rate_err) is True
    assert kernel_adapter._is_retryable_error(conn_err) is True
    assert kernel_adapter._is_retryable_error(timeout_err) is True
    assert kernel_adapter._is_retryable_error(TimeoutError("async timeout")) is True
    assert kernel_adapter._is_retryable_error(ConnectionError("socket closed")) is True
    assert kernel_adapter._is_retryable_error(Status429Exception()) is True

    assert kernel_adapter._is_retryable_error(auth_err) is False
    assert kernel_adapter._is_retryable_error(bad_req_err) is False
    assert kernel_adapter._is_retryable_error(ValueError("invalid logic")) is False
