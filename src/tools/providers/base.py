# Citrine v0.2.0
# src/tools/providers/base.py
# Version: 1
# Purpose: Base interface for tool providers.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

@dataclass
class ProviderToolDef:
    name: str
    description: str
    parameters: dict[str, Any]

class ToolProvider(ABC):
    """Base class for all tool providers."""
    
    async def initialize(self) -> None:
        """Initialize the provider (e.g. connect to external servers)."""
        pass
        
    async def shutdown(self) -> None:
        """Shutdown the provider and clean up resources."""
        pass
        
    @abstractmethod
    def list_tools(self) -> list[ProviderToolDef]:
        """Return the list of tools advertised by this provider."""
        pass
        
    @abstractmethod
    async def execute(self, name: str, args: dict) -> str:
        """Execute a tool by name with the given arguments."""
        pass
