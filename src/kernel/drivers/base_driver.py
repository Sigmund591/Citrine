# Citrine v0.0.7
# src/kernel/drivers/base_driver.py

from abc import ABC, abstractmethod
from typing import Any
from src.core.schemas import KernelRequest
import litellm

class LLMDriver(ABC):
    """Abstract base class for all LLM Provider Drivers."""
    
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.base_url = self.config.get("base_url", "http://127.0.0.2:11434")
        self.timeout = self.config.get("timeout_seconds", 120)

    @abstractmethod
    def format_request(self, request: KernelRequest, stream: bool = False) -> tuple[dict, list]:
        """
        Takes a KernelRequest and standardizes it into LiteLLM format.
        Returns a tuple of (kwargs_dict, messages_list).
        """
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

        # Subclasses should override and modify `kwargs` and `request.messages`
        # as necessary before returning them.
        return kwargs, request.messages
