# Citrine v0.2.0
# src/agents/session_log.py
# Version: 2
# Purpose: Typed turn-event storage and context projection pipeline.
# Primary: SessionLog, TurnEvent
#
# Owns:
#   - TurnEvent dataclass and the append/query API for session history.
#   - to_request() projection pipeline: _project_to_messages → _stamp_metadata
#     → _auto_frame_large_payloads → manage_context_budget → _cleanup.
#   - Metadata stamping ([Metadata: Time=... | Turn=N] prefixes).
#   - Auto-framing large user payloads as <context_document> blocks.
#   - v1 adapter for legacy session migration (to_v1_adapter).
#   - Disk serialization/deserialization (to_disk / from_disk).
#
# Does NOT own:
#   - The context budget algorithm itself (history.py: manage_context_budget).
#   - Token estimation (llm_utils.estimate_tokens — single source of truth).
#   - Session directory layout or file paths (memory_scribe.py).
#   - Appending events — callers (agent_loop.py) decide *when* to append.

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

        Runs as an ordered pipeline of small steps (each testable/readable in
        isolation) rather than one method doing everything inline:
          1. `_project_to_messages`   — schema projection only (one message
             per event, tagged with a transient `_kind` for the later steps).
          2. `_stamp_metadata`        — `[Metadata: ...]` prefixes + the
             `<tool_result>` wrapper for user/tool messages.
          3. `_auto_frame_large_payloads` — wraps oversized user messages in
             `<context_document>`. Must run AFTER stamping (frames the fully
             stamped content) and populates `_tokens` so the budget pass
             below doesn't need to re-estimate it.
          4. Insert the system message BEFORE trimming so its (large) token
             count is charged against the context budget.
          5. `manage_context_budget` — the SOLE trimming pass (hollows old
             tool results / drops old turns). Callers must not re-trim, and
             anything appended afterwards (ephemeral notices, semantic
             injection) must be small relative to reserve_tokens.
          6. `_cleanup_internal_fields` — strips the transient `_kind` /
             `_tokens` keys before the payload leaves this method.

        Args:
            payload_token_threshold: user messages estimated above this many
                tokens get Auto-Framed as a <context_document>. Wired to
                config `agent.payload_token_threshold`.
        """
        from src.agents.history import manage_context_budget

        payload = self._project_to_messages()
        self._stamp_metadata(payload)
        self._auto_frame_large_payloads(payload, payload_token_threshold)

        if system_content:
            payload.insert(0, {"role": "system", "content": system_content})

        manage_context_budget(payload, context_window, reserve_tokens)

        self._cleanup_internal_fields(payload)

        return payload

    def _project_to_messages(self) -> list[dict]:
        """Convert each TurnEvent into its base Litellm message dict.

        One message per event, same order, no metadata stamping and no
        auto-framing yet. Each message is tagged with a transient `_kind`
        field (and `_timestamp`/`_turn` for user/tool messages) so the later
        pipeline steps know which events are stampable without re-deriving
        that from the projected `role` (both "user"-kind and "notice"-kind
        events project to role "user", but only "user" gets a stamp).
        """
        payload: list[dict[str, Any]] = []
        for e in self.events:
            msg: dict[str, Any]
            if e.kind == "notice":
                msg = {
                    "role": "user",
                    "content": f"<system_notice>\n{e.content}\n</system_notice>",
                    "_kind": "notice",
                }
            elif e.kind == "user":
                msg = {
                    "role": "user",
                    "content": e.content,
                    "_kind": "user",
                    "_timestamp": e.timestamp,
                    "_turn": e.turn,
                }
            elif e.kind == "assistant":
                msg = {
                    "role": "assistant",
                    "content": e.content.strip() if e.content else "",
                    "_kind": "assistant",
                }
                if e.tool_calls:
                    msg["tool_calls"] = e.tool_calls
            elif e.kind == "tool":
                msg = {
                    "role": "tool",
                    "content": e.content,
                    "_kind": "tool",
                    "_timestamp": e.timestamp,
                    "_turn": e.turn,
                }
                if e.name:
                    msg["name"] = e.name
                if e.tool_call_id:
                    msg["tool_call_id"] = e.tool_call_id
            else:
                continue

            payload.append(msg)

        return payload

    def _stamp_metadata(self, payload: list[dict]) -> None:
        """Prefix user/tool message content with a `[Metadata: ...]` stamp and
        wrap tool content in `<tool_result>` tags. Mutates in place; consumes
        (pops) the transient `_timestamp`/`_turn` fields. Notice and assistant
        messages carry no stamp and are left untouched."""
        for msg in payload:
            kind = msg.get("_kind")
            if kind == "user":
                msg["content"] = (
                    f"[Metadata: Time={msg.pop('_timestamp')} | Turn={msg.pop('_turn')}]\n{msg['content']}"
                )
            elif kind == "tool":
                msg["content"] = (
                    f"[Metadata: Time={msg.pop('_timestamp')} | Turn={msg.pop('_turn')}]\n"
                    f"<tool_result>\n{msg['content']}\n</tool_result>"
                )

    def _auto_frame_large_payloads(self, payload: list[dict], payload_token_threshold: int) -> None:
        """Wrap oversized `user`-kind messages in a `<context_document>` block.

        Must run AFTER `_stamp_metadata` (frames the fully-stamped content)
        and BEFORE `manage_context_budget` (the `_tokens` estimate set here
        feeds directly into that budget pass, which reuses cached `_tokens`
        instead of re-estimating)."""
        from src.utils.llm_utils import estimate_tokens as _estimate_tokens_str

        for msg in payload:
            if msg.get("_kind") != "user":
                continue
            content = msg["content"]
            tokens = _estimate_tokens_str(content) + 50
            if tokens > payload_token_threshold and "<context_document" not in content:
                content = (
                    f"<context_document>\n{content}\n</context_document>\n\n"
                    "<system_notice>\nThe user has provided a large data payload above. "
                    "Please analyze the document and fulfill any instructions provided within the text.\n</system_notice>"
                )
                msg["content"] = content
                msg["_tokens"] = _estimate_tokens_str(content) + 50
            else:
                msg["_tokens"] = tokens

    def _cleanup_internal_fields(self, payload: list[dict]) -> None:
        """Strip transient pipeline-only keys before the payload is returned."""
        for msg in payload:
            msg.pop("_tokens", None)
            msg.pop("_kind", None)

