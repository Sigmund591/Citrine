# Citrine v0.0.1
# src/kernel/drivers/ollama_driver.py

import litellm
from typing import Any
from .base_driver import LLMDriver
from src.core.schemas import KernelRequest

class OllamaDriver(LLMDriver):
    """Driver for local Ollama instances. Maps endpoints to OpenAI compatibility layer."""

    def format_request(self, request: KernelRequest, stream: bool = False) -> tuple[dict, list]:
        kwargs, messages = super().format_request(request, stream)
        
        model_name = request.model
        api_base = self.base_url
        
        # Always route Ollama requests via its OpenAI compatibility layer
        if model_name.startswith("ollama/") or model_name.startswith("ollama_chat/"):
            model_name = model_name.split("/", 1)[1]
        if not model_name.startswith("openai/"):
            model_name = f"openai/{model_name}"
        if not api_base.endswith("/v1"):
            api_base = f"{api_base.rstrip('/')}/v1"
            
        kwargs["model"] = model_name
        kwargs["api_base"] = api_base
        kwargs["api_key"] = "ollama" # Required bypass for LiteLLM using OpenAI compat
        
        advanced = self.config.get("advanced_options", {}).copy()
        for k, v in advanced.items():
            kwargs[k] = v
            
        if request.model.startswith("ollama"):
            kwargs["num_predict"] = request.max_output_tokens
            if request.context_window:
                kwargs["num_ctx"] = request.context_window
                
        if request.enable_thinking:
            kwargs["think"] = True
            
        litellm.drop_params = False
            
        return kwargs, messages
