# Citrine v0.0.7
# src/core/schemas.py
# Version: 1
# Purpose: Defines the global state and strict schemas for agent and kernel payloads.
# Primary: WorkbenchState - Enforces typed state for the agent loop.

from pydantic import BaseModel, Field, ConfigDict
from typing import Any, Dict, Literal, Optional, List


# --- Kernel Adapter Types ---

class KernelRequest(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    messages: List[Dict[str, Any]]
    model: str
    max_output_tokens: int
    temperature: float = 0.2
    context_window: int
    enable_thinking: bool = False  # Triggers native out-of-band reasoning via kwargs["think"]=True
    reasoning_effort: Optional[str] = None # 'high', 'medium', 'low', 'none'
    tools: Optional[List[Dict[str, Any]]] = None

class KernelResponse(BaseModel):
    text: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    backend: Literal["litellm"]
    tool_calls: Optional[List[Dict[str, Any]]] = None

    # --- INSTRUMENTATION FIELDS ---
    context_limit: int = Field(default=0)
    duration: float = Field(default=0.0)
