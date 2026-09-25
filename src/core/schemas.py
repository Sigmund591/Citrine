# Citrine v0.3.0
# src/core/schemas.py
# Purpose: Shared data schemas for kernel payloads and session event types.
# Primary: KernelRequest, KernelResponse, TurnEvent

from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

# --- Kernel Adapter Types ---


class KernelRequest(BaseModel):
    messages: list[dict[str, Any]]
    model: str
    max_output_tokens: int
    temperature: float = 0.2
    context_window: int
    enable_thinking: bool = (
        False  # Triggers native out-of-band reasoning via kwargs["think"]=True
    )

    tools: list[dict[str, Any]] | None = None


class KernelResponse(BaseModel):
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    backend: Literal["litellm"]
    tool_calls: list[dict[str, Any]] | None = None

    # --- INSTRUMENTATION FIELDS ---
    context_limit: int = Field(default=0)
    duration: float = Field(default=0.0)


# --- Session Event Types ---


@dataclass
class TurnEvent:
    kind: Literal["user", "assistant", "tool", "system_notice"]
    content: str
    timestamp: str
    turn: int
    name: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    unlocked_tools: list[str] | None = None
    elapsed_ms: int | None = None
    thinking: str | None = None
    turn_context: dict[str, Any] | None = None

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}
