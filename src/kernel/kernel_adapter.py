# Citrine v0.1.0
# src/kernel/kernel_adapter.py
# Version: 1
# Purpose: Sends validated generation requests to the configured local model backend.
# Primary: KernelAdapter - Loads kernel config and normalizes responses into KernelResponse using LiteLLM.

import yaml
from pathlib import Path

import os

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
import litellm

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]

if __package__ in (None, ""):
    import sys

    sys.path.insert(0, str(WORKSPACE_ROOT))

from src.core.schemas import KernelRequest, KernelResponse  # type: ignore # noqa: E402


class KernelAdapter:
    def __init__(self, config_path: str = ".citrine/config.yaml"):
        config_file = Path(config_path)
        if not config_file.is_absolute():
            config_file = WORKSPACE_ROOT / config_file

        # Resolve configuration
        with open(config_file, "r", encoding="utf-8") as f:
            _raw = yaml.safe_load(f)
        self.full_config = _raw
        self.config = _raw.get("kernel", {})
        self.verbose = _raw.get("verbose", False)

        self.backend = self.config.get("backend", "ollama")
        
        if self.verbose:
            litellm.suppress_debug_info = False
            litellm.set_verbose = True
        else:
            litellm.suppress_debug_info = True
            litellm.set_verbose = False

        self.base_url = self.config.get("base_url", "http://127.0.0.2:11434")
        self.timeout = self.config.get("timeout_seconds", 120)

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
            advanced = self.config.get("advanced_options", {}).copy()
            for k, v in advanced.items():
                kwargs[k] = v
            kwargs["num_predict"] = request.max_output_tokens
            if request.enable_thinking:
                kwargs["think"] = True

        elif self.backend == "gemini":
            if "api_base" in kwargs:
                del kwargs["api_base"]

        elif self.backend == "openai":
            kwargs["api_base"] = self.base_url
            kwargs["api_key"] = "dummy"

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

        try:
            current_tokens = litellm.token_counter(
                model=request.model, messages=messages
            )
            if not current_tokens:
                current_tokens = int(len(str(messages)) / 4)
        except Exception:
            current_tokens = int(len(str(messages)) / 4)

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

            async for chunk in response:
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
                )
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
