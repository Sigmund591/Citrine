# Citrine
# tests/agents/test_llm_adapter_retries.py
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
    Timeout,
)

from src.agents.llm_adapter import LLMAdapter
from src.core.schemas import LLMRequest


@pytest.fixture
def llm_adapter():
    with patch(
        "src.agents.llm_adapter.citrine_config.raw",
        return_value={
            "llm": {
                "backend": "openrouter",
                "max_retries": 3,
                "retry_delay": 2.0,
            }
        },
    ):
        return LLMAdapter()


@pytest.fixture
def sample_request():
    return LLMRequest(
        model="google/gemini-3.8-flash",
        messages=[{"role": "user", "content": "Hello"}],
        temperature=0.2,
        max_output_tokens=100,
        context_window=4096,
    )


@pytest.mark.asyncio
async def test_generate_stream_retries_on_rate_limit_with_retry_after(
    llm_adapter, sample_request
):
    """Test 1: Mock LiteLLM raising RateLimitError with Retry-After on 1st call and succeeding on 2nd."""
    rate_err = RateLimitError(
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
        patch("src.agents.llm_adapter.litellm.acompletion", new=mock_acompletion),
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        chunks = [
            chunk async for chunk in llm_adapter.generate_stream(sample_request)
        ]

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
async def test_generate_stream_retries_on_connection_error(llm_adapter, sample_request):
    """Test 2: Mock connection error then success in generate_stream()."""
    conn_err = APIConnectionError(
        message="Connection reset by peer",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    call_count = 0

    async def mock_acompletion(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise conn_err

        async def fake_stream():
            yield MagicMock(
                choices=[
                    MagicMock(
                        delta=MagicMock(
                            content="Success response",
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
                usage=MagicMock(prompt_tokens=15, completion_tokens=8),
            )

        return fake_stream()

    with (
        patch("src.agents.llm_adapter.litellm.acompletion", new=mock_acompletion),
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        chunks = [
            chunk async for chunk in llm_adapter.generate_stream(sample_request)
        ]

        assert call_count == 2
        mock_sleep.assert_awaited_once_with(2.0)  # attempt 0 exponential backoff = 2.0 * (2^0)
        agent_chunks = [c for c in chunks if isinstance(c, tuple) and c[0] == "agent"]
        assert len(agent_chunks) == 1
        assert agent_chunks[0][1] == "Success response"
        telemetry = next(c for c in chunks if isinstance(c, dict))
        assert telemetry["completion_tokens"] == 8


@pytest.mark.asyncio
async def test_generate_stream_fails_immediately_on_auth_error(llm_adapter, sample_request):
    """Test 3: Mock AuthenticationError and verify it fails on attempt 0 without retrying."""
    auth_err = AuthenticationError(
        message="Invalid API Key provided",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    with (
        patch("src.agents.llm_adapter.litellm.acompletion", side_effect=auth_err) as mock_acompletion,
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        with pytest.raises(Exception, match=r"LiteLLM Transport Failure: .*Invalid API Key provided"):
            async for _ in llm_adapter.generate_stream(sample_request):
                pass

        assert mock_acompletion.call_count == 1
        mock_sleep.assert_not_called()


@pytest.mark.asyncio
async def test_generate_stream_exhausts_retries(llm_adapter, sample_request):
    """Test 4: Mock continuous RateLimitError and verify LiteLLM Transport Failure is raised after max_retries."""
    rate_err = RateLimitError(
        message="Rate limit exceeded",
        model="google/gemini-3.8-flash",
        llm_provider="openrouter",
    )

    with (
        patch("src.agents.llm_adapter.litellm.acompletion", side_effect=rate_err) as mock_acompletion,
        patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        with pytest.raises(Exception, match=r"LiteLLM Transport Failure: .*Rate limit exceeded"):
            async for _ in llm_adapter.generate_stream(sample_request):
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


def test_extract_retry_delay(llm_adapter):
    """Verify adaptive delay extraction across headers, JSON payloads, and exponential fallbacks."""
    # 1. From error.headers
    err1 = MockTransportError("Rate limited", headers={"Retry-After": "4.5"})
    assert llm_adapter._extract_retry_delay(err1, attempt=0) == 4.5

    # 2. From error.response.headers (case-insensitive)
    err2 = MockTransportError(
        "Rate limited", response=MagicMock(headers={"retry-after": "7"})
    )
    assert llm_adapter._extract_retry_delay(err2, attempt=0) == 7.0

    # 3. From error message payload (OpenRouter admission control regex)
    err3 = Exception('OpenRouter: {"error": "Admission control", "metadata": {"retry_after": 10}}')
    assert llm_adapter._extract_retry_delay(err3, attempt=0) == 10.0

    err3b = Exception('Upstream error "Retry-After": 15')
    assert llm_adapter._extract_retry_delay(err3b, attempt=0) == 15.0

    # 4. Exponential backoff fallback: 2.0 * (2^attempt)
    err4 = Exception("Plain error")
    assert llm_adapter._extract_retry_delay(err4, attempt=0) == 2.0
    assert llm_adapter._extract_retry_delay(err4, attempt=1) == 4.0
    assert llm_adapter._extract_retry_delay(err4, attempt=2) == 8.0

    # 5. Cap at 30 seconds
    err5 = MockTransportError("Rate limited", headers={"Retry-After": "120"})
    assert llm_adapter._extract_retry_delay(err5, attempt=0) == 30.0

    assert llm_adapter._extract_retry_delay(err4, attempt=6) == 30.0


def test_is_retryable_error(llm_adapter):
    """Verify classification of transient vs non-transient errors."""
    rate_err = RateLimitError(message="429", model="m", llm_provider="p")
    conn_err = APIConnectionError(message="conn", model="m", llm_provider="p")
    timeout_err = Timeout(message="timeout", model="m", llm_provider="p")
    auth_err = AuthenticationError(message="auth", model="m", llm_provider="p")
    bad_req_err = BadRequestError(message="bad req", model="m", llm_provider="p")

    class Status429Exception(Exception):
        status_code = 429

    assert llm_adapter._is_retryable_error(rate_err) is True
    assert llm_adapter._is_retryable_error(conn_err) is True
    assert llm_adapter._is_retryable_error(timeout_err) is True
    assert llm_adapter._is_retryable_error(TimeoutError("async timeout")) is True
    assert llm_adapter._is_retryable_error(ConnectionError("socket closed")) is True
    assert llm_adapter._is_retryable_error(Status429Exception()) is True

    assert llm_adapter._is_retryable_error(auth_err) is False
    assert llm_adapter._is_retryable_error(bad_req_err) is False
    assert llm_adapter._is_retryable_error(ValueError("invalid logic")) is False
