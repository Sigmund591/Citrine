# Citrine v0.3.0
# src/core/schemas.py
# Purpose: Shared data schemas for kernel payloads and session event types.
# Primary: KernelRequest, KernelResponse, TurnEvent

from dataclasses import dataclass, asdict
from typing import Any, Dict, Literal, Optional, List

from pydantic import BaseModel, Field


# --- Kernel Adapter Types ---


class KernelRequest(BaseModel):
    messages: List[Dict[str, Any]]
    model: str
    max_output_tokens: int
    temperature: float = 0.2
    context_window: int
    enable_thinking: bool = (
        False  # Triggers native out-of-band reasoning via kwargs["think"]=True
    )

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


# --- Session Event Types ---


@dataclass
class TurnEvent:
    kind: Literal["user", "assistant", "tool", "notice"]
    content: str
    timestamp: str
    turn: int
    name: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    unlocked_tools: list[str] | None = None
    elapsed_ms: int | None = None
    thinking: str | None = None

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}
