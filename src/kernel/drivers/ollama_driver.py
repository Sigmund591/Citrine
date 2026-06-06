# Citrine v0.0.8
# src/kernel/drivers/ollama_driver.py

from .base_driver import LLMDriver
from src.core.schemas import KernelRequest

class OllamaDriver(LLMDriver):
    """Driver for local Ollama instances. Maps endpoints to OpenAI compatibility layer."""

    def format_request(self, request: KernelRequest, stream: bool = False) -> tuple[dict, list]:
        kwargs, messages = super().format_request(request, stream)
        
        model_name = request.model
        api_base = self.base_url
        
        # Strip litellm prefixes if present in config, but we will use native ollama
        if model_name.startswith("ollama/") or model_name.startswith("ollama_chat/"):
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

        return kwargs, messages
