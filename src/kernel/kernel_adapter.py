# Citrine v0.0.1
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

from src.core.schemas import KernelRequest, KernelResponse

class KernelAdapter:
    def __init__(self, config_path: str = "config.yaml"):
        config_file = Path(config_path)
        if not config_file.is_absolute():
            config_file = WORKSPACE_ROOT / config_file

        # Resolve configuration
        with open(config_file, "r", encoding="utf-8") as f:
            _raw = yaml.safe_load(f)
        self.full_config = _raw
        self.config = _raw["kernel"]
            
        self.backend = self.config.get("backend", "ollama")
        self.base_url = self.config.get("base_url", "http://127.0.0.1:11434")
        self.timeout = self.config.get("timeout_seconds", 120)
        litellm.suppress_debug_info = True
        litellm.drop_params = (self.backend != "ollama")

    def _prepare_litellm_kwargs(self, request: KernelRequest, stream: bool = False) -> tuple[dict, list]:
        model_name = request.model
        api_base = self.base_url
        
        # Always route Ollama requests via its OpenAI compatibility layer
        # The native /api/chat endpoint often strips reasoning/thinking blocks.
        if self.backend == "ollama":
            if model_name.startswith("ollama/") or model_name.startswith("ollama_chat/"):
                model_name = model_name.split("/", 1)[1]
            if not model_name.startswith("openai/"):
                model_name = f"openai/{model_name}"
            if not api_base.endswith("/v1"):
                api_base = f"{api_base.rstrip('/')}/v1"
            
        messages = request.messages

        advanced = self.config.get("advanced_options", {}).copy()
        options = {**advanced}
        
        # Only inject native ollama options if we are using the native ollama_chat prefix
        if self.backend == "ollama" and model_name.startswith("ollama"):
            options["num_predict"] = request.max_output_tokens
            if request.context_window:
                options["num_ctx"] = request.context_window

        kwargs = {
            "model": model_name,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "timeout": self.timeout,
            **options
        }
        
        if api_base and self.backend != "gemini" and not model_name.startswith("gemini/"):
            kwargs["api_base"] = api_base
        
        if self.backend == "ollama":
            kwargs["api_key"] = "ollama" # Required bypass for LiteLLM using OpenAI compat
        
        if stream:
            kwargs["stream"] = True
            if "stream_options" not in kwargs:
                kwargs["stream_options"] = {"include_usage": True}
                

        if request.enable_thinking and self.backend == "ollama":
            kwargs["think"] = True

        if request.tools:
            kwargs["tools"] = request.tools
            
        return kwargs, messages

    def _calculate_telemetry_metrics(self, request: KernelRequest, messages: list) -> tuple[int, int]:
        try:
            limit = request.context_window if getattr(request, "context_window", None) else (litellm.get_max_tokens(request.model) or 4096)
        except Exception:
            limit = request.context_window if getattr(request, "context_window", None) else (8192 if request.model.startswith("qwen") else 4096)

        try:
            current_tokens = litellm.token_counter(model=request.model, messages=messages)
            if not current_tokens:
                current_tokens = int(len(str(messages)) / 4)
        except Exception:
            current_tokens = int(len(str(messages)) / 4)
            
        return limit, current_tokens

    def generate(self, request: KernelRequest) -> KernelResponse:
        """
        Sends the request to the configured backend using LiteLLM.
        """
        kwargs, messages = self._prepare_litellm_kwargs(request, stream=False)

        import time
        start_time = time.perf_counter()
        
        limit, current_tokens = self._calculate_telemetry_metrics(request, messages)

        try:
            response = litellm.completion(**kwargs)
            end_time = time.perf_counter()
            duration = end_time - start_time
            usage = getattr(response, "usage", None)
            p_tok = usage.prompt_tokens if usage and hasattr(usage, "prompt_tokens") else current_tokens
            c_tok = usage.completion_tokens if usage and hasattr(usage, "completion_tokens") else 0
            
            choices = getattr(response, "choices", [])
            choice = choices[0].message if choices else None
            
            thinking = getattr(choice, "reasoning_content", None) or getattr(choice, "thinking", None) or "" if choice else ""
            content  = choice.content or "" if choice else ""
            if thinking and not content:
                text = f"<think>{thinking}</think>"
            elif thinking:
                text = f"<think>{thinking}</think>{content}"
            else:
                text = content
                
            # Native tool calling for non-streaming response
            tool_calls = None
            if choice is not None and hasattr(choice, "tool_calls") and choice.tool_calls:
                tool_calls = [
                    {
                        "id": getattr(tc, "id", f"call_{i}"),
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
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
                tool_calls=tool_calls
            )
        except Exception as e:
            raise Exception(f"LiteLLM Transport Failure: {str(e)}")

    def generate_stream(self, request: KernelRequest):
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
            response = litellm.completion(**kwargs)
            in_thinking = False
            tool_calls_buffer = {}
            
            for chunk in response:
                if start_time is None:
                    start_time = time.perf_counter()
                    
                usage = getattr(chunk, "usage", None)
                if usage:
                    if hasattr(usage, "completion_tokens") and getattr(usage, "completion_tokens", None):
                        completion_tokens = usage.completion_tokens
                        
                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue
                    
                delta = choices[0].delta
                
                tool_calls_chunk = getattr(delta, "tool_calls", None)
                if tool_calls_chunk:
                    for tc in tool_calls_chunk:
                        idx = getattr(tc, "index", 0)
                        if idx not in tool_calls_buffer:
                            # Safely extract name and arguments, checking if function exists
                            func = getattr(tc, "function", None)
                            name = getattr(func, "name", "") if func else ""
                            args = getattr(func, "arguments", "") if func else ""
                            tool_calls_buffer[idx] = {
                                "id": getattr(tc, "id", f"call_{idx}"),
                                "type": "function",
                                "function": {"name": name, "arguments": args}
                            }
                        else:
                            func = getattr(tc, "function", None)
                            if func:
                                if hasattr(func, "name") and func.name:
                                    tool_calls_buffer[idx]["function"]["name"] += func.name
                                if hasattr(func, "arguments") and func.arguments:
                                    tool_calls_buffer[idx]["function"]["arguments"] += func.arguments

                # Thinking content arrives in reasoning_content for Ollama thinking models.
                # Wrap in <think> tags so the orchestrator state machine can handle it.
                thinking_chunk = getattr(delta, "reasoning_content", None) or getattr(delta, "thinking", None)
                if thinking_chunk:
                    if not in_thinking:
                        yield "<think>"
                        in_thinking = True
                    yield thinking_chunk
                
                content_chunk = getattr(delta, "content", None)
                if content_chunk:
                    if in_thinking:
                        yield "</think>"
                        in_thinking = False
                    yield content_chunk
            if in_thinking:
                yield "</think>"
                
            end_time = time.perf_counter()
            duration = end_time - start_time if start_time else 0
            
            final_tool_calls = list(tool_calls_buffer.values()) if tool_calls_buffer else None
            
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

