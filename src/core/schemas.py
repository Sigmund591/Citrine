# Citrine v0.5.0
# src/core/schemas.py
# Purpose: Shared data schemas for LLM payloads and session event types.
# Primary: LLMRequest, LLMResponse, TurnEvent, ToolCall

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

# --- Tool Call Types ---
#
# Wire format for OpenAI-style function-calling payloads.  Every producer
# (LLMAdapter, extract_xml_tools, synthetic calls in agent_loop) builds
# dicts conforming to ToolCall.  sanitize_json_arguments() returns
# SanitizedToolCall with the internal _parsed_arguments / _citrine_error
# keys attached — those are stripped before persistence so only ToolCall
# ever reaches disk or the next LLM request.


class ToolCallFunction(TypedDict):
    """The ``function`` payload inside a tool call."""
    name: str
    arguments: str  # Always a JSON string on the wire; parsed once by sanitize_json_arguments.


class ToolCall(TypedDict):
    """Wire-format tool call as produced by LLM backends and persisted to session logs."""
    id: str
    type: Literal["function"]
    function: ToolCallFunction


class SanitizedToolCall(ToolCall, total=False):
    """ToolCall enriched by sanitize_json_arguments() with internal-only keys.

    _parsed_arguments: pre-parsed dict from function.arguments (always present after sanitization).
    _citrine_error:    error message when arguments failed JSON parsing.

    These keys MUST be stripped before the tool call is persisted to session
    history or sent back to the LLM — the OpenAI wire format rejects unknown keys.
    """
    _parsed_arguments: dict[str, Any]
    _citrine_error: str


@dataclass
class ToolExecutionResult:
    """Structured execution output from ReAct loop tool dispatch.

    Replaces the legacy 5-element return tuple:
    (result_raw, unlocked_tools, is_error, target, elapsed_ms).
    """

    result: str
    unlocked_tools: list[str] = field(default_factory=list)
    is_error: bool = False
    target: str = ""
    elapsed_ms: int = 0

    def __iter__(self):
        """Allow tuple unpacking (result, unlocked_tools, is_error, target, elapsed_ms) for backward compatibility."""
        return iter(
            (
                self.result,
                self.unlocked_tools,
                self.is_error,
                self.target,
                self.elapsed_ms,
            )
        )


# --- LLM Adapter Types ---


class LLMRequest(BaseModel):
    messages: list[dict[str, Any]]
    model: str
    max_output_tokens: int
    temperature: float = 0.2
    context_window: int
    enable_thinking: bool = (
        False  # Triggers native out-of-band reasoning via kwargs["think"]=True
    )

    tools: list[dict[str, Any]] | None = None


class LLMResponse(BaseModel):
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    backend: Literal["litellm"]
    tool_calls: list[ToolCall] | None = None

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
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    unlocked_tools: list[str] | None = None
    elapsed_ms: int | None = None
    thinking: str | None = None
    turn_context: dict[str, Any] | None = None

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}
