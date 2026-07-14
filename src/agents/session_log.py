# Citrine v0.1.5
# src/agents/session_log.py
# Version: 1
# Purpose: Owns typed turn events, session migration, and context projection.
# Primary: SessionLog, TurnEvent

from dataclasses import dataclass, field, asdict
from typing import Any, Literal
from pathlib import Path
import json
import re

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

    def to_dict(self) -> dict:
        """Serialize exactly as the dataclass, excluding None values for compactness."""
        return {k: v for k, v in asdict(self).items() if v is not None}

class SessionLog:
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
            # For v1, raw_content was the pre-middleware content for user messages.
            # But we must also strip [Metadata: ...] prefixes from assistant/tool messages,
            # and <tool_result> wrappers from tool messages.
            clean_content = raw_content if raw_content is not None else content
            
            # Strip metadata prefix if present. v1 stamps varied by role:
            #   [Metadata: Time=... | Turn=N]                (user/assistant)
            #   [Metadata: Time=... | Turn=N | Tools=n/m]    (tool results)
            # Match the whole bracketed stamp rather than a fixed field list.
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

    def to_v1_adapter(self) -> list[dict]:
        """Temporary adapter view for components that still expect the flat list[dict]."""
        v1_list = []
        for e in self.events:
            v1_msg: dict[str, Any] = {
                "role": "user" if e.kind == "notice" else e.kind,
                "content": e.content,  # In adapter, this might be lacking wrappers, but for now we just map
                "timestamp": e.timestamp,
                "turn": e.turn
            }
            # For notice, v1 expected the <system_notice> wrapper
            if e.kind == "notice":
                v1_msg["content"] = f"<system_notice>\n{e.content}\n</system_notice>"
                
            # raw_content was populated for user messages
            if e.kind == "user":
                v1_msg["raw_content"] = e.content

            if e.name:
                v1_msg["name"] = e.name
            if e.tool_calls:
                v1_msg["tool_calls"] = e.tool_calls
            if e.tool_call_id:
                v1_msg["tool_call_id"] = e.tool_call_id
            if e.unlocked_tools:
                v1_msg["unlocked_tools"] = e.unlocked_tools
                
            v1_list.append(v1_msg)
        return v1_list

    def to_request(
        self,
        system_content: str,
        context_window: int,
        reserve_tokens: int,
        payload_token_threshold: int = 2000,
    ) -> list[dict]:
        """Project the session log into the Litellm payload format.

        Absorbs metadata stamping, tool-result wrapping, context budgeting,
        and auto-framing. Does NOT mutate the underlying events.

        Args:
            payload_token_threshold: user messages estimated above this many
                tokens get Auto-Framed as a <context_document>. Wired to
                config `agent.payload_token_threshold`.
        """
        from src.agents.history import manage_context_budget
        from src.core.llm_utils import estimate_tokens as _estimate_tokens_str

        payload = []
        for e in self.events:
            msg: dict[str, Any]
            if e.kind == "notice":
                content = f"<system_notice>\n{e.content}\n</system_notice>"
                msg = {"role": "user", "content": content}
            elif e.kind == "user":
                content = f"[Metadata: Time={e.timestamp} | Turn={e.turn}]\n{e.content}"
                msg = {"role": "user", "content": content}

                # Auto-Framing for large payloads
                tokens = _estimate_tokens_str(content) + 50
                if tokens > payload_token_threshold and "<context_document" not in content:
                    content = f"<context_document>\n{content}\n</context_document>\n\n<system_notice>\nThe user has provided a large data payload above. Please analyze the document and fulfill any instructions provided within the text.\n</system_notice>"
                    msg["content"] = content
                    msg["_tokens"] = _estimate_tokens_str(content) + 50
                else:
                    msg["_tokens"] = tokens

            elif e.kind == "assistant":
                msg = {"role": "assistant", "content": e.content.strip() if e.content else ""}
                if e.tool_calls:
                    msg["tool_calls"] = e.tool_calls
            elif e.kind == "tool":
                content = (
                    f"[Metadata: Time={e.timestamp} | Turn={e.turn}]\n"
                    f"<tool_result>\n{e.content}\n</tool_result>"
                )
                msg = {"role": "tool", "content": content}
                if e.name:
                    msg["name"] = e.name
                if e.tool_call_id:
                    msg["tool_call_id"] = e.tool_call_id
            else:
                continue

            payload.append(msg)

        # Insert the system message BEFORE trimming so its (large) token count
        # is charged against the context budget. manage_context_budget pins the
        # system message and the first user message, so neither is ever dropped.
        if system_content:
            payload.insert(0, {"role": "system", "content": system_content})

        # Single trimming pass (hollows old tool results / drops old turns).
        # This is the ONLY place trimming runs — callers must not re-trim, and
        # anything appended to the returned list afterwards (ephemeral notices,
        # semantic injection) must be small relative to reserve_tokens.
        manage_context_budget(payload, context_window, reserve_tokens)

        # Cleanup internal _tokens field
        for msg in payload:
            msg.pop("_tokens", None)

        return payload
