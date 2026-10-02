# Citrine v0.5.0
# src/core/schemas.py
# Purpose: Shared data schemas for LLM payloads and session event types.
# Primary: LLMRequest, LLMResponse, TurnEvent, ToolCall

import json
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
# --- Human-in-the-Loop (HITL) Contracts ---


class ApprovalRequest(TypedDict):
    """Payload contract emitted when a gated tool requires user approval."""

    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_level: str
    target: str
    diff: str | None


class ApprovalDecision(dict):
    """Approval decision contract representing user HITL gate response.

    Inherits from dict for JSON wire serialization and TypedDict compatibility,
    while supporting backward-compatible 2-element tuple unpacking:
    `approved, err_msg = decision`.
    """

    def __init__(
        self,
        approved: bool,
        reason: str | None = None,
        modified_args: dict[str, Any] | None = None,
        **kwargs: Any,
    ):
        super().__init__(
            approved=approved,
            reason=reason,
            modified_args=modified_args,
            **kwargs,
        )

    @property
    def approved(self) -> bool:
        return bool(self.get("approved", False))

    @property
    def reason(self) -> str | None:
        return self.get("reason")

    @property
    def modified_args(self) -> dict[str, Any] | None:
        return self.get("modified_args")

    def __iter__(self):
        """Allow tuple unpacking (approved, reason) for backward compatibility."""
        return iter((self.approved, self.reason))


def normalize_approval_decision(
    decision: Any,
    default_reject_msg: str = "[TOOL SKIPPED] User rejected execution.",
) -> ApprovalDecision:
    """Normalize raw approval responses (str, dict, ApprovalDecision) into an ApprovalDecision."""
    if isinstance(decision, ApprovalDecision):
        return decision
    if isinstance(decision, dict):
        approved = bool(decision.get("approved", False))
        reason = decision.get("reason")
        if not approved and not reason:
            reason = default_reject_msg
        mod_args = decision.get("modified_args")
        if isinstance(mod_args, str):
            try:
                mod_args = json.loads(mod_args)
            except (json.JSONDecodeError, TypeError):
                pass
        return ApprovalDecision(
            approved=approved,
            reason=reason,
            modified_args=mod_args if isinstance(mod_args, dict) else None,
        )
    if isinstance(decision, str):
        is_approved = decision.strip().lower() == "approve"
        return ApprovalDecision(
            approved=is_approved,
            reason=None if is_approved else default_reject_msg,
            modified_args=None,
        )
    return ApprovalDecision(
        approved=False,
        reason=default_reject_msg,
        modified_args=None,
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
    tps: float | None = None
    thinking: str | None = None
    turn_context: dict[str, Any] | None = None

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}
