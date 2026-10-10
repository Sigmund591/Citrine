# Citrine
# src/agents/llm_adapter.py
# Purpose: Single source of truth for generation throughput calculation (`generate_stream()`),
#          OpenRouter reasoning configuration payloads, and backend LLM execution. Sole calculator
#          of final duration, stream duration, and TPS metrics (with pre-buffered burst detection).
# Primary: LLMAdapter - Loads model config and normalizes responses into LLMResponse using LiteLLM.
#

import asyncio
import logging
import os
import re
import time
from typing import Any

import litellm
from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
    Timeout,
)

from src.core import config as citrine_config
from src.core.schemas import LLMRequest, LLMResponse, ToolCall  # type: ignore
from src.utils.llm_utils import estimate_tokens

logger = logging.getLogger("citrine.agents.llm_adapter")


class LLMAdapter:
    def __init__(self):
        # Use the shared config singleton so that config.reload() propagates everywhere.
        # Previously LLMAdapter parsed config.yaml independently, producing a stale copy.
        _raw = citrine_config.raw()
        self.full_config = _raw
        self.config = _raw.get("llm", {})
        self.verbose = _raw.get("verbose", False)

        self.backend = citrine_config.get_active_backend(self.config)

        self.max_retries = int(self.config.get("max_retries", 3))
        self.retry_delay = float(self.config.get("retry_delay", 2.0))

        if not os.environ.get("OPENROUTER_API_KEY") or not os.environ.get("GEMINI_API_KEY"):
            try:
                from dotenv import load_dotenv
                load_dotenv()
            except ImportError:
                pass

        if self.verbose:
            litellm.set_verbose = True  # type: ignore
        else:
            litellm.set_verbose = False  # type: ignore
            litellm.suppress_debug_info = True  # type: ignore

        self._resolve_backend_settings()

    def _resolve_backend_settings(self) -> None:
        """Resolve base_url and timeout for the current active backend."""
        self.base_url = citrine_config.resolve_backend_base_url(self.backend, self.config)
        self.timeout = self.config.get("timeout_seconds", 300)

    def set_backend(self, backend: str) -> None:
        """Switch active backend for this LLM adapter."""
        self.backend = backend
        self.config["active_backend"] = backend
        self._resolve_backend_settings()

    def _think_kwarg(self, request: LLMRequest) -> bool | None:
        """Resolve the think boolean flag for models supporting think-channel toggles.

        Returns:
            True if thinking is explicitly enabled for this request.
            False if the model is thinking-capable but thinking is disabled (e.g. recovery turn).
            None if thinking is not configured / not applicable.
        """
        if request.enable_thinking:
            return True
        if self.config.get("enable_model_thinking", False):
            # Model is thinking-capable but this request forces the think
            # channel OFF (forced finalization / stranded recovery). Never
            # sent to non-thinking models, which reject the parameter.
            return False
        return None

    def _is_retryable_error(self, error: Exception) -> bool:
        """Determines if a transport error is transient and eligible for retry."""
        if isinstance(error, (AuthenticationError, BadRequestError)):
            return False
        if isinstance(
            error,
            (
                RateLimitError,
                APIConnectionError,
                Timeout,
                TimeoutError,
                ConnectionError,
            ),
        ):
            return True
        status_code = getattr(error, "status_code", None)
        if status_code == 429:
            return True
        return False

    def _extract_retry_delay(self, error: Exception, attempt: int) -> float:
        """Extract retry delay in seconds from error headers/body or calculate exponential backoff."""
        headers = getattr(error, "headers", None)
        if not headers:
            # litellm errors carry the HTTP response on transport failures;
            # plain Exceptions don't, so probe via getattr instead of attribute access.
            resp = getattr(error, "response", None)
            if resp is not None:
                headers = getattr(resp, "headers", None)

        retry_val = None
        if headers and hasattr(headers, "items"):
            for k, v in headers.items():
                if k.lower() == "retry-after":
                    retry_val = v
                    break

        if retry_val is not None:
            try:
                return min(max(0.1, float(retry_val)), 30.0)
            except (ValueError, TypeError):
                pass

        err_str = str(error)
        match = re.search(
            r'["\']?(?:retry[-_]after)["\']?\s*[:=]\s*["\']?(\d+(?:\.\d+)?)["\']?',
            err_str,
            re.IGNORECASE,
        )
        if match:
            try:
                return min(max(0.1, float(match.group(1))), 30.0)
            except (ValueError, TypeError):
                pass

        if self.retry_delay <= 0:
            return 0.0
        return min(max(0.1, self.retry_delay * (2**attempt)), 30.0)

    def _prepare_litellm_kwargs(
        self, request: LLMRequest, stream: bool = False
    ) -> tuple[dict[str, Any], list]:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "timeout": self.timeout,
        }

        if stream:
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}

        if request.tools:
            kwargs["tools"] = request.tools

        backend = request.backend or self.backend
        base_url = (
            citrine_config.resolve_backend_base_url(backend, self.config)
            if request.backend and request.backend != self.backend
            else self.base_url
        )

        if backend == "ollama":
            model_name = request.model
            api_base = base_url
            if model_name.startswith("ollama/") or model_name.startswith(
                "ollama_chat/"
            ):
                model_name = model_name.split("/", 1)[1]
            kwargs["model"] = f"ollama_chat/{model_name}"
            if api_base.endswith("/v1") or api_base.endswith("/v1/"):
                api_base = api_base.replace("/v1", "").rstrip("/")
            kwargs["api_base"] = api_base

            backend_cfg = citrine_config.get_backend_config(self.config, "ollama")
            for k, v in backend_cfg.items():
                if k in ("base_url", "models"):
                    continue  # Citrine-only; already resolved in __init__
                kwargs[k] = v
            kwargs["num_predict"] = request.max_output_tokens
            think = self._think_kwarg(request)
            if think is not None:
                kwargs["think"] = think

        elif backend in ("gemini", "google"):
            model_name = request.model
            if not model_name.startswith("gemini/"):
                kwargs["model"] = f"gemini/{model_name}"
            kwargs.pop("api_base", None)
            api_key = citrine_config.resolve_backend_api_key("gemini", self.config) or citrine_config.resolve_backend_api_key("google", self.config)
            if api_key:
                kwargs["api_key"] = api_key

        elif backend == "openrouter":
            # LiteLLM natively routes openrouter/* models using
            # OPENROUTER_API_KEY from environment or config. Auto-prefix
            # the model name if the user didn't include it.
            model_name = request.model
            if not model_name.startswith("openrouter/"):
                kwargs["model"] = f"openrouter/{model_name}"
            kwargs.pop("api_base", None)

            api_key = citrine_config.resolve_backend_api_key("openrouter", self.config)
            if api_key:
                kwargs["api_key"] = api_key

            # OpenRouter standardized reasoning payload:
            # Accepts top-level `reasoning: {"effort": ..., "max_tokens": ..., "exclude": false}`
            extra_body_val = kwargs.setdefault("extra_body", {})
            extra_body: dict[str, Any] = (
                extra_body_val if isinstance(extra_body_val, dict) else {}
            )
            kwargs["extra_body"] = extra_body
            if request.enable_thinking:
                reasoning_payload: dict[str, Any] = {"exclude": False}
                if request.reasoning_effort and not citrine_config.is_reasoning_disabled(request.reasoning_effort):
                    reasoning_payload["effort"] = request.reasoning_effort
                elif request.reasoning_tokens:
                    reasoning_payload["max_tokens"] = request.reasoning_tokens

                extra_body["reasoning"] = reasoning_payload
                kwargs["include_reasoning"] = True
            elif self.config.get("enable_model_thinking", False) and not request.enable_thinking:
                # Forced finalization or stranded recovery turn lobotomy:
                # suppress reasoning for models where thinking is toggleable.
                # For models with mandatory reasoning on OpenRouter, exclude: True / effort: "none"
                # returns HTTP 400 Bad Request. Fall back to lowest supported effort with exclude: False.
                is_mandatory = False
                fallback_effort = "low"
                try:
                    from src.core.openrouter_models import find_openrouter_model

                    om = find_openrouter_model(request.model)
                    if om and om.reasoning and om.reasoning.mandatory:
                        is_mandatory = True
                        fallback_effort = om.reasoning.get_lowest_effort() or "low"
                except Exception:  # noqa: BLE001
                    pass

                if is_mandatory:
                    extra_body["reasoning"] = {"effort": fallback_effort, "exclude": False}
                else:
                    extra_body["reasoning"] = {"effort": "none", "exclude": True}

        elif backend == "openai":
            kwargs["api_base"] = base_url
            api_key = citrine_config.resolve_backend_api_key("openai", self.config) or "dummy"
            kwargs["api_key"] = api_key
            if request.reasoning_effort and not citrine_config.is_reasoning_disabled(request.reasoning_effort):
                kwargs["reasoning_effort"] = request.reasoning_effort

        elif backend == "anthropic":
            model_name = request.model
            if not model_name.startswith("anthropic/"):
                kwargs["model"] = f"anthropic/{model_name}"
            kwargs.pop("api_base", None)
            api_key = citrine_config.resolve_backend_api_key("anthropic", self.config)
            if api_key:
                kwargs["api_key"] = api_key

        elif backend == "llamacpp":
            model_name = request.model
            if not model_name.startswith("openai/"):
                kwargs["model"] = f"openai/{model_name}"

            api_base = base_url
            # Auto-correct the base URL if the user left the Ollama default in config
            if api_base == citrine_config.DEFAULT_OLLAMA_URL:
                api_base = "http://127.0.0.1:8080/v1"
            elif not (api_base.endswith("/v1") or api_base.endswith("/v1/")):
                api_base = api_base.rstrip("/") + "/v1"

            kwargs["api_base"] = api_base
            kwargs["api_key"] = os.environ.get("OPENAI_API_KEY", "dummy")

            # Backend-specific options → extra_body
            backends = self.config.get("backends", {})
            backend_cfg = backends.get("llamacpp", {}) if isinstance(backends, dict) else {}
            extra = backend_cfg.copy() if backend_cfg else {}
            extra.pop("base_url", None)  # Citrine-only; already resolved in __init__
            extra.pop("models", None)

            # Thinking support: llama-server with --jinja respects
            # "think": true/false in the request body for <think>-capable models.
            think = self._think_kwarg(request)
            if think is not None:
                extra["think"] = think

            if extra:
                kwargs["extra_body"] = extra

        return kwargs, request.messages

    def _calculate_telemetry_metrics(
        self, request: LLMRequest, messages: list
    ) -> tuple[int, int]:
        try:
            limit = (
                request.context_window
                if getattr(request, "context_window", None)
                else (litellm.get_max_tokens(request.model) or 4096)
            )
        except Exception:
            limit = (
                request.context_window
                if getattr(request, "context_window", None)
                else (8192 if request.model.startswith("qwen") else 4096)
            )

        current_tokens = estimate_tokens(str(messages))

        return limit, current_tokens

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """
        Sends the request to the configured backend using LiteLLM with automatic retry & backoff.
        """
        kwargs, messages = self._prepare_litellm_kwargs(request, stream=False)

        limit, current_tokens = self._calculate_telemetry_metrics(request, messages)

        for attempt in range(self.max_retries + 1):
            start_time = time.perf_counter()
            try:
                response = await litellm.acompletion(**kwargs)  # type: ignore
                end_time = time.perf_counter()
                duration = end_time - start_time
                usage = getattr(response, "usage", None)
                p_tok = (
                    usage.prompt_tokens
                    if usage and hasattr(usage, "prompt_tokens")
                    else current_tokens
                )
                c_tok = (
                    usage.completion_tokens
                    if usage and hasattr(usage, "completion_tokens")
                    else 0
                )

                choices = getattr(response, "choices", [])
                choice = choices[0].message if choices else None

                content = choice.content or "" if choice else ""
                text = content

                # Native tool calling for non-streaming response
                tool_calls: list[ToolCall] | None = None
                if (
                    choice is not None
                    and hasattr(choice, "tool_calls")
                    and choice.tool_calls
                ):
                    tool_calls = [
                        {
                            "id": getattr(tc, "id", f"call_{i}"),
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for i, tc in enumerate(choice.tool_calls)
                    ]

                return LLMResponse(
                    text=text,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    backend="litellm",
                    context_limit=limit,
                    duration=duration,
                    tool_calls=tool_calls,
                )
            except Exception as e:
                if self._is_retryable_error(e) and attempt < self.max_retries:
                    delay = self._extract_retry_delay(e, attempt)
                    logging.warning(
                        f"LLMAdapter transport error ({type(e).__name__}: {e}). "
                        f"Retrying in {delay:.2f}s (attempt {attempt + 1}/{self.max_retries})..."
                    )
                    await asyncio.sleep(delay)
                    continue
                raise Exception(f"LiteLLM Transport Failure: {e!s}")

        raise Exception("LiteLLM Transport Failure: Max retries exceeded without response")

    async def generate_stream(self, request: LLMRequest):
        """
        Yields raw text chunks from the model as they are generated.
        Uses the same kwargs as generate() with stream=True added.
        """
        kwargs, messages = self._prepare_litellm_kwargs(request, stream=True)

        limit, current_tokens = self._calculate_telemetry_metrics(request, messages)

        request_start_time = time.perf_counter()
        response = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await litellm.acompletion(**kwargs)  # type: ignore
                break
            except Exception as e:
                if self._is_retryable_error(e) and attempt < self.max_retries:
                    delay = self._extract_retry_delay(e, attempt)
                    logging.warning(
                        f"LLMAdapter transport error ({type(e).__name__}: {e}). "
                        f"Retrying in {delay:.2f}s (attempt {attempt + 1}/{self.max_retries})..."
                    )
                    await asyncio.sleep(delay)
                    continue
                raise Exception(f"LiteLLM Transport Failure: {e!s}")

        if response is None:
            raise Exception("LiteLLM Transport Failure: Failed to initialize stream")

        try:
            first_chunk_time = None
            chunk_count = 0
            completion_tokens = 0
            # All generated text (content + reasoning + tool args), used to
            # estimate output tokens when the backend never reports usage.
            generated_text_parts: list[str] = []
            tool_calls_buffer: dict[int, ToolCall] = {}
            last_finish_reason = None

            async for chunk in response:  # type: ignore
                chunk_count += 1
                if first_chunk_time is None:
                    first_chunk_time = time.perf_counter()

                usage = getattr(chunk, "usage", None)
                if usage:
                    raw_c_tok = getattr(usage, "completion_tokens", None)
                    if isinstance(raw_c_tok, (int, float)):
                        completion_tokens = int(raw_c_tok)

                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue

                fr = getattr(choices[0], "finish_reason", None)
                if fr:
                    last_finish_reason = fr

                delta = choices[0].delta

                tool_calls_chunk = getattr(delta, "tool_calls", None)
                if tool_calls_chunk:
                    for tc in tool_calls_chunk:
                        idx = getattr(tc, "index", 0)
                        tc_id = getattr(tc, "id", None)

                        # Fix LiteLLM/Ollama bug where multiple parallel tool calls all get index=0
                        if (
                            idx in tool_calls_buffer
                            and tc_id
                            and tool_calls_buffer[idx].get("id") != tc_id
                        ):
                            idx = max(tool_calls_buffer.keys()) + 1

                        if idx not in tool_calls_buffer:
                            # Safely extract name and arguments, checking if function exists
                            func = getattr(tc, "function", None)
                            name = getattr(func, "name", "") if func else ""
                            args = getattr(func, "arguments", "") if func else ""
                            tool_calls_buffer[idx] = {
                                "id": getattr(tc, "id", f"call_{idx}"),
                                "type": "function",
                                "function": {"name": name, "arguments": args},
                            }
                        else:
                            func = getattr(tc, "function", None)
                            if func:
                                if hasattr(func, "name") and func.name:
                                    tool_calls_buffer[idx]["function"]["name"] += (
                                        func.name
                                    )
                                if hasattr(func, "arguments") and func.arguments:
                                    tool_calls_buffer[idx]["function"]["arguments"] += (
                                        func.arguments
                                    )
                                    if isinstance(func.arguments, str):
                                        generated_text_parts.append(func.arguments)

                thinking_chunk = getattr(delta, "reasoning_content", None) or getattr(
                    delta, "thinking", None
                ) or getattr(delta, "reasoning", None)
                if thinking_chunk:
                    if isinstance(thinking_chunk, str):
                        generated_text_parts.append(thinking_chunk)
                    yield ("thinking", thinking_chunk)

                content_chunk = getattr(delta, "content", None)
                if content_chunk:
                    if isinstance(content_chunk, str):
                        generated_text_parts.append(content_chunk)
                    yield ("agent", content_chunk)

            end_time = time.perf_counter()
            total_duration = end_time - request_start_time
            stream_duration = end_time - first_chunk_time if first_chunk_time else 0.0

            final_tool_calls = (
                list(tool_calls_buffer.values()) if tool_calls_buffer else None
            )

            # Some OpenAI-compatible routers (OpenRouter upstreams, vLLM
            # configs) never send a usage chunk. Fall back to estimating the
            # generated text so tps reflects tokens/sec, not SSE chunks/sec.
            if not completion_tokens and total_duration > 0:
                completion_tokens = estimate_tokens(
                    "".join(p for p in generated_text_parts if p)
                )

            # Detect pre-buffered socket bursts: When upstream cloud routers/models
            # (e.g. OpenRouter with Gemini tool calls) buffer the generation server-side
            # and dump hundreds/thousands of tokens in 1-2 chunks or a few milliseconds,
            # stream_duration reflects network socket read speed rather than model inference latency.
            # In that case, total_duration represents the true generation elapsed time.
            raw_stream_tps = (
                completion_tokens / stream_duration if stream_duration > 0 else 0.0
            )
            is_buffered_burst = (
                chunk_count <= 2
                or stream_duration < 0.2
                or raw_stream_tps > 2000.0
            ) and completion_tokens > 20

            if is_buffered_burst:
                duration = total_duration
                stream_tps = (
                    completion_tokens / total_duration if total_duration > 0 else 0.0
                )
            else:
                duration = stream_duration if stream_duration > 0 else total_duration
                stream_tps = completion_tokens / duration if duration > 0 else 0.0

            if last_finish_reason == "length":
                logger.warning(
                    f"LLMAdapter: Model generation truncated by context limit or max_tokens "
                    f"(model='{request.model}', finish_reason='length', prompt_tokens={current_tokens}, "
                    f"completion_tokens={completion_tokens}, context_limit={limit})."
                )
            elif is_buffered_burst:
                logger.info(
                    f"LLMAdapter: Stream completed (buffered burst) in {duration:.2f}s "
                    f"(model='{request.model}', finish_reason='{last_finish_reason}', "
                    f"prompt_tokens={current_tokens}, completion_tokens={completion_tokens}, "
                    f"tps={stream_tps:.1f}, socket_drain={stream_duration:.2f}s, chunks={chunk_count})."
                )
            else:
                logger.info(
                    f"LLMAdapter: Stream completed in {duration:.2f}s "
                    f"(model='{request.model}', finish_reason='{last_finish_reason}', "
                    f"prompt_tokens={current_tokens}, completion_tokens={completion_tokens}, "
                    f"tps={stream_tps:.1f})."
                )

            yield {
                "duration": duration,
                "total_duration": total_duration,
                "stream_duration": stream_duration,
                "prompt_tokens": current_tokens,
                "completion_tokens": completion_tokens,
                "tps": stream_tps,
                "context_limit": limit,
                "tool_calls": final_tool_calls,
                "finish_reason": last_finish_reason,
            }
        except Exception as e:
            err_str = str(e)
            raise Exception(f"LiteLLM Transport Failure: {err_str}")

