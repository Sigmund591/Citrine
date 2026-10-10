# Citrine
# src/core/schemas.py
# Purpose: Single source of truth for LLM payloads, session event types, and tool contracts.
#          Governs wire format payloads (`ToolCall`, `SanitizedToolCall`) and execution contracts
#          (`ToolExecutionResult` consumed by `ToolResultFormatter` and `SessionLog`).
# Primary: LLMRequest, LLMResponse, TurnEvent, ToolCall, ToolExecutionResult

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator

from src.core.config import DEFAULT_CONTEXT_WINDOW, DEFAULT_MAX_OUTPUT_TOKENS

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


FINAL_ANSWER_TOOL = "final_answer"
# Argument keys models use for the answer text, in priority order.
FINAL_TEXT_KEYS = ("content", "answer", "response", "text")


def find_final_answer_call(tool_calls: list[ToolCall] | None) -> ToolCall | None:
    """Return the first final_answer call in a tool-call batch, if any."""
    for tc in tool_calls or []:
        if isinstance(tc, dict) and tc.get("function", {}).get("name") == FINAL_ANSWER_TOOL:
            return tc
    return None


def final_answer_text(tool_call: ToolCall) -> str:
    """Read the answer text out of a final_answer call's JSON arguments."""
    try:
        args = json.loads(tool_call.get("function", {}).get("arguments") or "{}")
    except (ValueError, TypeError):
        return ""
    if not isinstance(args, dict):
        return ""
    for key in FINAL_TEXT_KEYS:
        if args.get(key):
            return str(args[key])
    return ""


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

    Inherits from dict for JSON wire serialization and TypedDict compatibility.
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
    backend: str | None = None
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    temperature: float = 0.2
    context_window: int = DEFAULT_CONTEXT_WINDOW
    enable_thinking: bool = (
        False  # Triggers native out-of-band reasoning via kwargs["think"]=True
    )
    reasoning_effort: str | None = None  # e.g. "low", "medium", "high", "max", "none"
    reasoning_tokens: int | None = None  # Specific token budget for reasoning

    tools: list[dict[str, Any]] | None = None

    @field_validator("backend", mode="before")
    @classmethod
    def _coerce_backend(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, str):
            return v
        if hasattr(v, "_mock_name"):
            return "mock"
        return str(v)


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

    @property
    def display_text(self) -> str:
        """The user-visible text of this event.

        The final response is stored once, as the arguments of the assistant
        event's final_answer call. Readers (restore, copy-last, turn.md, FTS)
        take it from here instead of from a duplicate trailing message. Free text
        beside the call is commentary and is not the response.
        """
        if self.kind == "assistant":
            call = find_final_answer_call(self.tool_calls)
            if call is not None:
                text = final_answer_text(call)
                if text.strip():
                    return text
        return self.content or ""

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}
