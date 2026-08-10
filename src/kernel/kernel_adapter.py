# Citrine v0.2.0
# src/kernel/kernel_adapter.py
# Purpose: Sends validated generation requests to the configured model backend.
# Primary: KernelAdapter - Loads kernel config and normalizes responses into KernelResponse using LiteLLM.
#
# Owns:
#   - Normalizing backend API differences (Ollama vs Llama.cpp vs Gemini vs OpenAI vs OpenRouter).
#   - Wrapping LiteLLM stream iteration and exception translation.
#
# Does NOT own:
#   - System prompt assembly (prompt_builder.py).
#   - Context trimming or token budget enforcement (history.py).
#   - Extracting tool calls from JSON/XML (tool_parser.py).

import logging
import os

import litellm

from src.core.schemas import KernelRequest, KernelResponse  # type: ignore # noqa: E402
from src.core import config as citrine_config
from src.utils.llm_utils import estimate_tokens


class KernelAdapter:
    def __init__(self):
        # Use the shared config singleton so that config.reload() propagates everywhere.
        # Previously KernelAdapter parsed config.yaml independently, producing a stale copy.
        _raw = citrine_config.raw()
        self.full_config = _raw
        self.config = _raw.get("kernel", {})
        self.verbose = _raw.get("verbose", False)

        self.backend = self.config.get("backend", "ollama")

        if self.verbose:
            litellm.suppress_debug_info = False
            litellm.set_verbose = True  # type: ignore
        else:
            litellm.suppress_debug_info = True
            litellm.set_verbose = False  # type: ignore

        # Per-backend base_url with sensible defaults.
        # Resolution order: custom_base_url (global override) → active backend's
        # options block → hardcoded default per backend.
        _backend_defaults = {
            "ollama": "http://127.0.0.1:11434",
            "llamacpp": "http://127.0.0.1:8080/v1",
            "openai": "https://api.openai.com/v1",
        }
        _backend_opts = self.config.get(f"{self.backend}_options", {}) or {}
        self.base_url = (
            self.config.get("custom_base_url")
            or self.config.get("base_url")  # backward compat with old configs
            or _backend_opts.get("base_url")
            or _backend_defaults.get(self.backend, "http://127.0.0.1:11434")
        )
        self.timeout = self.config.get("timeout_seconds", 300)

    def _prepare_litellm_kwargs(
        self, request: KernelRequest, stream: bool = False
    ) -> tuple[dict, list]:
        kwargs = {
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

        if self.backend == "ollama":
            model_name = request.model
            api_base = self.base_url
            if model_name.startswith("ollama/") or model_name.startswith(
                "ollama_chat/"
            ):
                model_name = model_name.split("/", 1)[1]
            kwargs["model"] = f"ollama_chat/{model_name}"
            if api_base.endswith("/v1") or api_base.endswith("/v1/"):
                api_base = api_base.replace("/v1", "").rstrip("/")
            kwargs["api_base"] = api_base
            ollama_opts = self.config.get("ollama_options", {})
            if not ollama_opts:
                ollama_opts = self.config.get("advanced_options", {})
                if ollama_opts:
                    logging.warning(
                        "kernel.advanced_options is deprecated. "
                        "Use kernel.ollama_options instead."
                    )
            for k, v in ollama_opts.items():
                if k == "base_url":
                    continue  # Citrine-only; already resolved in __init__
                kwargs[k] = v
            kwargs["num_predict"] = request.max_output_tokens
            if request.enable_thinking:
                kwargs["think"] = True
            elif self.config.get("enable_model_thinking", False):
                # Model is thinking-capable but this request forces the think
                # channel OFF (forced finalization / stranded recovery). Never
                # sent to non-thinking models, which reject the parameter.
                kwargs["think"] = False

        elif self.backend == "gemini":
            if "api_base" in kwargs:
                del kwargs["api_base"]

        elif self.backend == "openrouter":
            # LiteLLM natively routes openrouter/* models using
            # OPENROUTER_API_KEY from the environment. Auto-prefix
            # the model name if the user didn't include it.
            model_name = request.model
            if not model_name.startswith("openrouter/"):
                kwargs["model"] = f"openrouter/{model_name}"
            if "api_base" in kwargs:
                del kwargs["api_base"]
                
            # OpenRouter requires an explicit flag to return reasoning tokens
            # for toggleable models (like Claude 3.7). Uses LiteLLM's native
            # kwarg — it handles the provider-specific body injection internally.
            if self.config.get("enable_model_thinking", False) and request.enable_thinking:
                kwargs["include_reasoning"] = True

        elif self.backend == "openai":
            kwargs["api_base"] = self.base_url
            # Use a real key from the environment when available (e.g. OpenAI API),
            # fall back to "dummy" for local servers that don't need auth.
            kwargs["api_key"] = os.environ.get("OPENAI_API_KEY", "dummy")

        elif self.backend == "llamacpp":
            model_name = request.model
            if not model_name.startswith("openai/"):
                kwargs["model"] = f"openai/{model_name}"

            api_base = self.base_url
            # Auto-correct the base URL if the user left the Ollama default in config
            if api_base == "http://127.0.0.1:11434":
                api_base = "http://127.0.0.1:8080/v1"
            elif not (api_base.endswith("/v1") or api_base.endswith("/v1/")):
                api_base = api_base.rstrip("/") + "/v1"

            kwargs["api_base"] = api_base
            kwargs["api_key"] = os.environ.get("OPENAI_API_KEY", "dummy")

            # Backend-specific options → extra_body
            llama_opts = self.config.get("llamacpp_options", {})
            if not llama_opts:
                llama_opts = self.config.get("advanced_options", {})
                if llama_opts:
                    logging.warning(
                        "kernel.advanced_options is deprecated. "
                        "Use kernel.llamacpp_options instead."
                    )
            extra = llama_opts.copy() if llama_opts else {}
            extra.pop("base_url", None)  # Citrine-only; already resolved in __init__

            # Thinking support: llama-server with --jinja respects
            # "think": true/false in the request body for <think>-capable models.
            if request.enable_thinking:
                extra["think"] = True
            elif self.config.get("enable_model_thinking", False):
                extra["think"] = False

            if extra:
                kwargs["extra_body"] = extra

        return kwargs, request.messages

    def _calculate_telemetry_metrics(
        self, request: KernelRequest, messages: list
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

    async def generate(self, request: KernelRequest) -> KernelResponse:
        """
        Sends the request to the configured backend using LiteLLM.
        """
        kwargs, messages = self._prepare_litellm_kwargs(request, stream=False)

        import time

        start_time = time.perf_counter()

        limit, current_tokens = self._calculate_telemetry_metrics(request, messages)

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
            tool_calls = None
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

            return KernelResponse(
                text=text,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                backend="litellm",
                context_limit=limit,
                duration=duration,
                tool_calls=tool_calls,
            )
        except Exception as e:
            raise Exception(f"LiteLLM Transport Failure: {str(e)}")

    async def generate_stream(self, request: KernelRequest):
        """
        Yields raw text chunks from the model as they are generated.
        Uses the same kwargs as generate() with stream=True added.
        """
        kwargs, messages = self._prepare_litellm_kwargs(request, stream=True)

        import time

        limit, current_tokens = self._calculate_telemetry_metrics(request, messages)

        try:
            start_time = None
            completion_tokens = 0
            response = await litellm.acompletion(**kwargs)  # type: ignore
            tool_calls_buffer = {}

            async for chunk in response:  # type: ignore
                if start_time is None:
                    start_time = time.perf_counter()

                usage = getattr(chunk, "usage", None)
                if usage:
                    if hasattr(usage, "completion_tokens") and getattr(
                        usage, "completion_tokens", None
                    ):
                        completion_tokens = usage.completion_tokens

                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue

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

                thinking_chunk = getattr(delta, "reasoning_content", None) or getattr(
                    delta, "thinking", None
                ) or getattr(delta, "reasoning", None)
                if thinking_chunk:
                    yield ("thinking", thinking_chunk)

                content_chunk = getattr(delta, "content", None)
                if content_chunk:
                    yield ("agent", content_chunk)

            end_time = time.perf_counter()
            duration = end_time - start_time if start_time else 0

            final_tool_calls = (
                list(tool_calls_buffer.values()) if tool_calls_buffer else None
            )

            yield {
                "duration": duration,
                "prompt_tokens": current_tokens,
                "completion_tokens": completion_tokens,
                "context_limit": limit,
                "tool_calls": final_tool_calls,
            }
        except Exception as e:
            err_str = str(e)
            raise Exception(f"LiteLLM Transport Failure: {err_str}")
