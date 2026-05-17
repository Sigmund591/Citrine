# Citrine v0.0.1
# src/kernel/drivers/factory.py

from typing import Any
from .base_driver import LLMDriver
from .ollama_driver import OllamaDriver
from .gemini_driver import GeminiDriver

class DriverFactory:
    """Instantiates the correct Provider Driver based on backend configuration."""
    
    @staticmethod
    def get_driver(backend: str, config: dict[str, Any]) -> LLMDriver:
        backend = backend.lower().strip()
        if backend == "ollama":
            return OllamaDriver(config)
        elif backend == "gemini":
            return GeminiDriver(config)
        
        # Fallback to Ollama
        return OllamaDriver(config)
