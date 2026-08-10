# Citrine v0.2.0
# src/core/schemas.py
# Purpose: Shared data schemas for kernel payloads and session event types.
# Primary: KernelRequest, KernelResponse, TurnEvent, SessionLog

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, Literal, Optional, List
import json
import re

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

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}


class SessionLog:
    """Pure data layer: typed turn-event storage and serialization.

    Contains only append, serialize/deserialize, and migration logic.
    The LLM-payload projection pipeline (to_request, stamping, framing)
    lives in src.agents.session_log.SessionLog, which subclasses this.
    """

    def __init__(self, events: list[TurnEvent] | None = None):
        self.events: list[TurnEvent] = events or []

    def append(self, kind: Literal["user", "assistant", "tool", "notice"], content: str, timestamp: str, turn: int, **kwargs) -> TurnEvent:
        event = TurnEvent(
            kind=kind,
            content=content,
            timestamp=timestamp,
            turn=turn,
            **kwargs
        )
        self.events.append(event)
        return event

    def to_disk(self) -> dict:
        return {
            "schema_version": 2,
            "events": [e.to_dict() for e in self.events]
        }

    @classmethod
    def from_disk(cls, path: Path) -> "SessionLog":
        if not path.exists():
            return cls()

        data = json.loads(path.read_text(encoding="utf-8"))

        # If it's a list, it's a v1 chat_history.json
        if isinstance(data, list):
            return cls._from_v1(data)

        # v2 schema
        schema_version = data.get("schema_version")
        if schema_version == 2:
            events = [TurnEvent(**e) for e in data.get("events", [])]
            return cls(events)

        raise ValueError(f"Unknown schema format in {path}")

    @classmethod
    def _from_v1(cls, chat_history: list[dict]) -> "SessionLog":
        """Migrate v1 flat list[dict] to v2 TurnEvents."""
        events = []
        for msg in chat_history:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            raw_content = msg.get("raw_content")

            # 1. Determine kind
            kind = role
            # If user message starts with <system_notice>, it's a notice
            if role == "user" and content.strip().startswith("<system_notice>"):
                kind = "notice"

            # 2. Extract clean content
            clean_content = raw_content if raw_content is not None else content

            # Strip metadata prefix if present.
            clean_content = re.sub(r"^\[Metadata:[^\]]*\]\n", "", clean_content)

            # Strip <tool_result> wrappers
            if kind == "tool":
                clean_content = re.sub(r"^<tool_result>\n", "", clean_content)
                clean_content = re.sub(r"\n</tool_result>$", "", clean_content)

            # Strip <system_notice> wrappers for notices
            if kind == "notice":
                clean_content = re.sub(r"^<system_notice>\n?", "", clean_content)
                clean_content = re.sub(r"\n?</system_notice>$", "", clean_content)

            event = TurnEvent(
                kind=kind,
                content=clean_content.strip() if kind == "notice" else clean_content,
                timestamp=msg.get("timestamp", ""),
                turn=msg.get("turn", 0),
                name=msg.get("name"),
                tool_calls=msg.get("tool_calls"),
                tool_call_id=msg.get("tool_call_id"),
                unlocked_tools=msg.get("unlocked_tools")
            )
            events.append(event)

        return cls(events)
