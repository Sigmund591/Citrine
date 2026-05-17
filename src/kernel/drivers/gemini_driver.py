# Citrine v0.0.1
# src/kernel/drivers/gemini_driver.py

import litellm
from typing import Any
from .base_driver import LLMDriver
from src.core.schemas import KernelRequest

class GeminiDriver(LLMDriver):
    """Driver for Google Gemini models via API Studio."""

    def format_request(self, request: KernelRequest, stream: bool = False) -> tuple[dict, list]:
        kwargs, messages = super().format_request(request, stream)
        
        # We explicitly omit api_base for Gemini so LiteLLM doesn't try
        # to route this to Vertex AI via the local Ollama URL.
        if "api_base" in kwargs:
            del kwargs["api_base"]
            
        # Drop unsupported parameters safely
        litellm.drop_params = True
        
        return kwargs, messages
