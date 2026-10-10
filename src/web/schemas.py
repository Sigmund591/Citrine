# Citrine
# src/web/schemas.py
# Purpose: Single source of truth for Web WebSocket protocol and REST data contracts.
#          Sole authority for inbound client commands (`WSCommandMessage`, `parse_client_message()`),
#          outbound server broadcasts (`WSEventMessage`), and REST request/response models.

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

# ── Base Schema ───────────────────────────────────────────────────────────────

class BaseWebSchema(BaseModel):
    """Base schema for web payload models."""
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


# ── REST API Request Models ───────────────────────────────────────────────────

class RollbackSessionRequest(BaseWebSchema):
    """Payload to roll back a session to a target turn number."""
    turn_number: int


class SelectModelRequest(BaseWebSchema):
    """Payload to select or switch the active LLM model/backend."""
    model: str
    backend: str | None = None
    session_id: str | None = None
    reasoning_effort: str | None = None
    reasoning_tokens: int | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None


class ToggleCapabilityRequest(BaseWebSchema):
    """Payload to toggle a single tool or skill capability."""
    kind: str  # "tool" or "skill"
    name: str
    enabled: bool
    session_id: str | None = None
    fanout: bool = False


class ToggleAllCapabilitiesRequest(BaseWebSchema):
    """Payload to bulk toggle all tools or skills."""
    kind: str  # "tools" or "skills"
    enabled: bool
    items: list[str] = Field(default_factory=list)
    session_id: str | None = None
    fanout: bool = False


class TTSRequest(BaseWebSchema):
    """Payload for text-to-speech audio synthesis requests."""
    text: str


class TTSStreamChunk(BaseWebSchema):
    """Streaming audio chunk payload emitted as an NDJSON line by /api/tts/stream."""
    idx: int
    text: str
    audio: str



# ── Inbound Client Messages (Client → Server over WebSocket) ──────────────────

class WSUserMessage(BaseWebSchema):
    """User message submitted to the agent turn loop."""
    type: Literal["user_message"] = "user_message"
    content: str = ""


class WSCommandAction(BaseWebSchema):
    """Slash command invocation executed from the chat box."""
    type: Literal["command"] = "command"
    command: str


class WSAbortMessage(BaseWebSchema):
    """Abort signal to cancel an active running turn."""
    type: Literal["abort"] = "abort"


class WSRollbackTurnMessage(BaseWebSchema):
    """Request to roll back session state to a target turn."""
    type: Literal["rollback_turn"] = "rollback_turn"
    turn_number: int = 1


class WSSelectModelMessage(BaseWebSchema):
    """Session-scoped model or provider selection."""
    type: Literal["select_model"] = "select_model"
    model: str
    backend: str | None = None
    reasoning_effort: str | None = None
    reasoning_tokens: int | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None


class WSToggleToolMessage(BaseWebSchema):
    """Toggle a specific tool on/off for the active session."""
    type: Literal["toggle_tool"] = "toggle_tool"
    name: str
    enabled: bool = True


class WSToggleAllToolsMessage(BaseWebSchema):
    """Toggle all tools on/off for the active session."""
    type: Literal["toggle_all_tools"] = "toggle_all_tools"
    enabled: bool = True


class WSToggleSkillMessage(BaseWebSchema):
    """Toggle a specific skill on/off for the active session."""
    type: Literal["toggle_skill"] = "toggle_skill"
    name: str
    enabled: bool = True


class WSToggleAllSkillsMessage(BaseWebSchema):
    """Bulk toggle skills on/off for the active session."""
    type: Literal["toggle_all_skills"] = "toggle_all_skills"
    enabled: bool = True
    skills: list[str] = Field(default_factory=list)


class WSApprovalResponse(BaseWebSchema):
    """Human-in-the-loop approval decision response for a gated tool."""
    type: Literal["approval_response"] = "approval_response"
    tool_call_id: str
    decision: Any = "reject"
    reason: str | None = None
    modified_args: dict[str, Any] | None = None


# Discriminated union of all incoming client actions
WSCommandMessage = Annotated[
    Union[
        WSUserMessage,
        WSCommandAction,
        WSAbortMessage,
        WSRollbackTurnMessage,
        WSSelectModelMessage,
        WSToggleToolMessage,
        WSToggleAllToolsMessage,
        WSToggleSkillMessage,
        WSToggleAllSkillsMessage,
        WSApprovalResponse,
    ],
    Field(discriminator="type"),
]


# ── Outbound Server Broadcasts (Server → Client over WebSocket) ───────────────

class BaseWSEvent(BaseModel):
    """Base schema for server broadcast events."""
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class WSSessionInitEvent(BaseWSEvent):
    """Initial session handshake emitted upon WebSocket connection."""
    type: Literal["session_init"] = "session_init"
    session_id: str
    model: str
    backend: str = "unknown"
    context_window: int | None = None
    max_output_tokens: int | None = None
    commands: list[dict[str, Any]] = Field(default_factory=list)
    memory: dict[str, Any] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    disabled_tools: list[str] = Field(default_factory=list)
    disabled_skills: list[str] = Field(default_factory=list)
    is_busy: bool = False
    seq: int = 0
    turns: list[dict[str, Any]] = Field(default_factory=list)
    status: dict[str, Any] = Field(default_factory=dict)
    tool_budget: dict[str, Any] = Field(default_factory=dict)
    skill: str = "—"
    reasoning_effort: str | None = None


class WSNoticeEvent(BaseWSEvent):
    """System notice notification."""
    type: Literal["notice"] = "notice"
    text: str
    level: str = "info"
    seq: int | None = None


class WSClearTimelineEvent(BaseWSEvent):
    """Signal to clear frontend visual timeline."""
    type: Literal["clear_timeline"] = "clear_timeline"
    seq: int | None = None


class WSToggleSidebarEvent(BaseWSEvent):
    """Signal to toggle the UI sidebar."""
    type: Literal["toggle_sidebar"] = "toggle_sidebar"
    seq: int | None = None


class WSStatusEvent(BaseWSEvent):
    """Runtime status update with optional throughput metrics."""
    type: Literal["status"] = "status"
    state: str | None = None
    tps: float | None = None
    ctx_pct: float | None = None
    memory: dict[str, Any] | None = None
    seq: int | None = None


class WSSetTurnEvent(BaseWSEvent):
    """Active turn context switch."""
    type: Literal["set_turn"] = "set_turn"
    turn_id: str
    skill: str
    seq: int | None = None


class WSToolBudgetEvent(BaseWSEvent):
    """Current tool invocation budget usage."""
    type: Literal["tool_budget"] = "tool_budget"
    used: int
    total: int
    seq: int | None = None


class WSTurnStartEvent(BaseWSEvent):
    """Signal that a new turn has started."""
    type: Literal["turn_start"] = "turn_start"
    turn_number: int
    seq: int | None = None


class WSTurnResponseEvent(BaseWSEvent):
    """Agent final turn response presentation."""
    type: Literal["turn_response"] = "turn_response"
    content: str
    title: str = "Agent"
    next_steps: list[str] = Field(default_factory=list)
    tps: float | None = None
    telemetry: dict[str, Any] | None = None
    seq: int | None = None


class WSTurnCompleteEvent(BaseWSEvent):
    """Signal that the active turn has concluded."""
    type: Literal["turn_complete"] = "turn_complete"
    seq: int | None = None


class WSTurnRollbackEvent(BaseWSEvent):
    """Signal that a rollback was performed."""
    type: Literal["turn_rollback"] = "turn_rollback"
    target_turn: int
    turns: list[dict[str, Any]] = Field(default_factory=list)
    reverted_files: list[str] = Field(default_factory=list)
    seq: int | None = None


class WSUserMessageEvent(BaseWSEvent):
    """Echo of a submitted user message to subscribers."""
    type: Literal["user_message"] = "user_message"
    turn_number: int
    content: str
    seq: int | None = None


class WSTelemetryEvent(BaseWSEvent):
    """Hardware or token telemetry snapshot."""
    type: Literal["telemetry"] = "telemetry"
    telemetry: dict[str, Any] = Field(default_factory=dict)
    seq: int | None = None


class WSToolStartEvent(BaseWSEvent):
    """Tool execution initiation."""
    type: Literal["tool_start"] = "tool_start"
    tool_call_id: str
    name: str
    target: str = ""
    seq: int | None = None


class WSToolStdoutEvent(BaseWSEvent):
    """Streaming output chunk from a running tool."""
    type: Literal["tool_stdout"] = "tool_stdout"
    tool_call_id: str
    text: str
    seq: int | None = None


class WSToolEndEvent(BaseWSEvent):
    """Tool execution termination with exit status."""
    type: Literal["tool_end"] = "tool_end"
    name: str
    target: str = ""
    status: str = "success"
    tool_call_id: str = ""
    tps: float | None = None
    elapsed_ms: int | None = None
    seq: int | None = None


class WSBlockStartEvent(BaseWSEvent):
    """Streaming presentation block start."""
    type: Literal["block_start"] = "block_start"
    title: str
    kind: str = "agent"
    style: str = "accent"
    seq: int | None = None


class WSChunkEvent(BaseWSEvent):
    """Streaming text chunk inside an open presentation block."""
    type: Literal["chunk"] = "chunk"
    text: str
    seq: int | None = None


class WSBlockEndEvent(BaseWSEvent):
    """Streaming presentation block end."""
    type: Literal["block_end"] = "block_end"
    seq: int | None = None


class WSWorkGroupEndEvent(BaseWSEvent):
    """Signal that the active work group has completed."""
    type: Literal["work_group_end"] = "work_group_end"
    seq: int | None = None


class WSApprovalRequestEvent(BaseWSEvent):
    """HITL tool execution approval request broadcast."""
    type: Literal["approval_request"] = "approval_request"
    tool_call_id: str
    name: str
    target: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    diff: str | None = None
    seq: int | None = None


class WSApprovalResolvedEvent(BaseWSEvent):
    """HITL tool execution approval resolution broadcast."""
    type: Literal["approval_resolved"] = "approval_resolved"
    tool_call_id: str
    decision: str
    seq: int | None = None


class WSModelChangedEvent(BaseWSEvent):
    """Notification that the active model has switched."""
    type: Literal["model_changed"] = "model_changed"
    model: str
    backend: str
    reasoning_effort: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    seq: int | None = None


class WSCapabilitiesUpdatedEvent(BaseWSEvent):
    """Notification of tool/skill enable/disable state changes."""
    type: Literal["capabilities_updated"] = "capabilities_updated"
    disabled_tools: list[str] = Field(default_factory=list)
    disabled_skills: list[str] = Field(default_factory=list)
    seq: int | None = None


class WSErrorEvent(BaseWSEvent):
    """Protocol or runtime error notification."""
    type: Literal["error"] = "error"
    text: str
    level: str = "error"
    seq: int | None = None


class WSSessionClosingEvent(BaseWSEvent):
    """Notification that the session is shutting down / closing."""
    type: Literal["session_closing"] = "session_closing"
    seq: int | None = None


# Discriminated union of all server events
WSEventMessage = Annotated[
    Union[
        WSSessionInitEvent,
        WSNoticeEvent,
        WSClearTimelineEvent,
        WSToggleSidebarEvent,
        WSStatusEvent,
        WSSetTurnEvent,
        WSToolBudgetEvent,
        WSTurnStartEvent,
        WSTurnResponseEvent,
        WSTurnCompleteEvent,
        WSTurnRollbackEvent,
        WSUserMessageEvent,
        WSTelemetryEvent,
        WSToolStartEvent,
        WSToolStdoutEvent,
        WSToolEndEvent,
        WSBlockStartEvent,
        WSChunkEvent,
        WSBlockEndEvent,
        WSWorkGroupEndEvent,
        WSApprovalRequestEvent,
        WSApprovalResolvedEvent,
        WSModelChangedEvent,
        WSCapabilitiesUpdatedEvent,
        WSErrorEvent,
        WSSessionClosingEvent,
    ],
    Field(discriminator="type"),
]


# ── Adapters & Parsers ────────────────────────────────────────────────────────

WS_COMMAND_ADAPTER: TypeAdapter[WSCommandMessage] = TypeAdapter(WSCommandMessage)
WS_EVENT_ADAPTER: TypeAdapter[WSEventMessage] = TypeAdapter(WSEventMessage)


def parse_client_message(data: Any) -> WSCommandMessage:
    """Parse and validate an incoming client WebSocket message."""
    return WS_COMMAND_ADAPTER.validate_python(data)


def parse_server_event(data: Any) -> WSEventMessage:
    """Parse and validate an outgoing server WebSocket broadcast event."""
    return WS_EVENT_ADAPTER.validate_python(data)


__all__ = [
    "BaseWSEvent",
    "BaseWebSchema",
    "RollbackSessionRequest",
    "SelectModelRequest",
    "TTSRequest",
    "TTSStreamChunk",
    "ToggleAllCapabilitiesRequest",
    "ToggleCapabilityRequest",
    "WSAbortMessage",
    "WSApprovalRequestEvent",
    "WSApprovalResolvedEvent",
    "WSApprovalResponse",
    "WSBlockEndEvent",
    "WSBlockStartEvent",
    "WSCapabilitiesUpdatedEvent",
    "WSChunkEvent",
    "WSClearTimelineEvent",
    "WSCommandAction",
    "WSCommandMessage",
    "WSErrorEvent",
    "WSEventMessage",
    "WSModelChangedEvent",
    "WSNoticeEvent",
    "WSRollbackTurnMessage",
    "WSSelectModelMessage",
    "WSSessionClosingEvent",
    "WSSessionInitEvent",
    "WSSetTurnEvent",
    "WSStatusEvent",
    "WSTelemetryEvent",
    "WSToggleAllSkillsMessage",
    "WSToggleAllToolsMessage",
    "WSToggleSidebarEvent",
    "WSToggleSkillMessage",
    "WSToggleToolMessage",
    "WSToolBudgetEvent",
    "WSToolEndEvent",
    "WSToolStartEvent",
    "WSToolStdoutEvent",
    "WSTurnCompleteEvent",
    "WSTurnResponseEvent",
    "WSTurnRollbackEvent",
    "WSTurnStartEvent",
    "WSUserMessage",
    "WSUserMessageEvent",
    "WSWorkGroupEndEvent",
    "parse_client_message",
    "parse_server_event",
]
