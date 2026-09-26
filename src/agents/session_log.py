# Citrine v0.5.0
# src/agents/session_log.py
# Purpose: Typed turn-event storage, serialization, and LLM-payload projection pipeline.
# Primary: SessionLog

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, Self, TypedDict

import orjson
import yaml

from src.core.schemas import TurnEvent


class _PipelineMsg(TypedDict, total=False):
    role: str
    content: str
    name: str | None
    tool_calls: list[dict] | None
    tool_call_id: str | None
    _kind: Literal["user", "assistant", "tool", "system_notice"]
    _tokens: int
    _elapsed_ms: int | None
    _turn: int | None
    _turn_context: dict[str, Any] | None


class ToolResultFormatter:
    """Encapsulates the tool-result archival policy for SessionLog.

    SessionLog delegates the "should this raw result be archived?" decision
    to this formatter so that the session-event layer owns what gets stored,
    while the actual disk write is performed by the injected archiver (e.g.
    MemoryScribe.archive_if_large).
    """

    def __init__(
        self,
        output_folder: str,
        max_chars: int,
        archiver: Callable[[str, str, str, int], Awaitable[str]],
    ):
        self.output_folder = output_folder
        self.max_chars = max_chars
        self.archiver = archiver

    async def format(self, tool_name: str, result: str) -> str:
        """Apply the archival policy to a raw tool result."""
        if len(result) <= self.max_chars:
            return result
        return await self.archiver(tool_name, result, self.output_folder, self.max_chars)


class SessionLog:
    """Typed turn-event storage, serialization, and LLM projection pipeline.

    Manages append, disk serialization/deserialization, v1->v2 migration,
    and projecting events into Litellm request message payloads.
    """

    def __init__(self, events: list[TurnEvent] | None = None):
        self.events: list[TurnEvent] = events or []

    def append(
        self,
        kind: Literal["user", "assistant", "tool", "system_notice"],
        content: str,
        timestamp: str,
        turn: int,
        **kwargs: Any,
    ) -> TurnEvent:
        event = TurnEvent(
            kind=kind,
            content=content,
            timestamp=timestamp,
            turn=turn,
            **kwargs,
        )
        self.events.append(event)
        return event

    async def append_tool_result(
        self,
        tool_name: str,
        result: str,
        timestamp: str,
        turn: int,
        formatter: ToolResultFormatter | None = None,
        **kwargs: Any,
    ) -> TurnEvent:
        """Append a tool event, applying the configured archival formatter first.

        This is the single entry point for persisting raw tool output. The
        formatter (if provided) decides whether the result is archived to disk
        and replaced with a compact excerpt; SessionLog stores the final form.
        """
        stored_result = result
        if formatter is not None:
            stored_result = await formatter.format(tool_name, result)
        return self.append("tool", stored_result, timestamp, turn, **kwargs)

    def to_disk(self) -> dict:
        return {
            "schema_version": 2,
            "events": [e.to_dict() for e in self.events],
        }

    @classmethod
    def from_disk(cls, path: Path) -> Self:
        if not path.exists():
            return cls()

        data = orjson.loads(path.read_bytes())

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
    def _from_v1(cls, chat_history: list[dict]) -> Self:
        """Migrate v1 flat list[dict] to v2 TurnEvents."""
        events = []
        for msg in chat_history:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            raw_content = msg.get("raw_content")

            # 1. Determine kind
            kind = role
            # If user message starts with <system_notice>, it's a system_notice
            if role == "user" and content.strip().startswith("<system_notice>"):
                kind = "system_notice"

            # 2. Extract clean content
            clean_content = raw_content if raw_content is not None else content

            # Strip metadata prefix if present.
            clean_content = re.sub(r"^\[Metadata:[^\]]*\]\n", "", clean_content)

            # Strip <tool_result> wrappers
            if kind == "tool":
                clean_content = re.sub(r"^<tool_result>\n", "", clean_content)
                clean_content = re.sub(r"\n</tool_result>$", "", clean_content)

            # Strip <system_notice> wrappers for notices
            if kind == "system_notice":
                clean_content = re.sub(r"^<system_notice>\n?", "", clean_content)
                clean_content = re.sub(r"\n?</system_notice>$", "", clean_content)

            event = TurnEvent(
                kind=kind,
                content=clean_content.strip() if kind == "system_notice" else clean_content,
                timestamp=msg.get("timestamp", ""),
                turn=msg.get("turn", 0),
                name=msg.get("name"),
                tool_calls=msg.get("tool_calls"),
                tool_call_id=msg.get("tool_call_id"),
                unlocked_tools=msg.get("unlocked_tools"),
            )
            events.append(event)

        return cls(events)

    def to_request(
        self,
        system_content: str,
        context_window: int,
        reserve_tokens: int,
        payload_token_threshold: int = 2000,
        session_id: str | None = None,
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
             anything appended afterwards (ephemeral nudges) must be small
             relative to reserve_tokens.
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

        evicted = manage_context_budget(payload, context_window, reserve_tokens)

        if evicted:
            capped = evicted[-15:]
            ledger = "<evicted_history>\n" + "\n".join(capped) + "\n</evicted_history>"
            insert_idx = 1 if payload and payload[0].get("role") == "system" else 0
            payload.insert(
                insert_idx,
                {
                    "role": "user",
                    "content": f"<system_notice>\n{ledger}\n</system_notice>",
                    "_kind": "system_notice",
                },
            )

        self._cleanup_internal_fields(payload)

        return payload

    def _project_to_messages(self) -> list[dict[str, Any]]:
        """Convert each TurnEvent into its base Litellm message dict.

        One message per event, same order, no metadata stamping and no
        auto-framing yet. Each message is tagged with a transient `_kind`
        field (and `_elapsed_ms`/`_turn` for tool messages) so the later
        pipeline steps know which events are stampable without re-deriving
        that from the projected `role` (both "user"-kind and "system_notice"-kind
        events project to role "user", but only "user" gets a stamp).
        """
        payload: list[dict[str, Any]] = []
        for e in self.events:
            msg: _PipelineMsg
            if e.kind == "system_notice":
                msg = {
                    "role": "user",
                    "content": f"<system_notice>\n{e.content}\n</system_notice>",
                    "_kind": "system_notice",
                }
            elif e.kind == "user":
                msg = {
                    "role": "user",
                    "content": e.content,
                    "_kind": "user",
                }
                if getattr(e, "turn_context", None):
                    msg["_turn_context"] = e.turn_context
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
                    "_elapsed_ms": e.elapsed_ms,
                    "_turn": e.turn,
                }
                if e.name:
                    msg["name"] = e.name
                if e.tool_call_id:
                    msg["tool_call_id"] = e.tool_call_id
            else:
                continue

            payload.append(dict(msg))

        return payload

    def _stamp_metadata(self, payload: list[dict[str, Any]]) -> None:
        """Wrap tool content in `<tool_result>` tags and prepend `<execution_metrics>` if elapsed_ms is present.
        Prepend `<system_notice>` turn telemetry to user messages if `_turn_context` is present.
        Assistant and system_notice messages carry no stamp and are left untouched."""
        for msg in payload:
            kind = msg.get("_kind")
            if kind == "tool":
                turn = msg.pop("_turn", None)
                elapsed_ms = msg.pop("_elapsed_ms", None)
                metrics_attrs = []
                if elapsed_ms is not None:
                    metrics_attrs.append(f'elapsed_ms="{elapsed_ms}"')
                if turn is not None and turn > 0:
                    metrics_attrs.append(f'turn="{turn}"')
                elapsed_tag = f'<execution_metrics {" ".join(metrics_attrs)} />\n' if metrics_attrs else ""
                msg["content"] = f"{elapsed_tag}<tool_result>\n{msg['content']}\n</tool_result>"
            elif kind == "user":
                turn_context = msg.pop("_turn_context", None)
                if turn_context and isinstance(turn_context, dict):
                    wm_content = turn_context.pop("working_memory", None)
                    telemetry_yaml = yaml.dump(turn_context, default_flow_style=False, sort_keys=False).strip()
                    notice = f"<system_notice>\n{telemetry_yaml}\n</system_notice>\n"
                    if wm_content:
                        notice += f"<working_memory>\n{wm_content}\n</working_memory>\n"
                    msg["content"] = f"{notice}{msg['content']}"


    def _auto_frame_large_payloads(self, payload: list[dict[str, Any]], payload_token_threshold: int) -> None:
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

    def _cleanup_internal_fields(self, payload: list[dict[str, Any]]) -> None:
        """Strip transient pipeline-only keys before the payload is returned."""
        for msg in payload:
            msg.pop("_tokens", None)
            msg.pop("_kind", None)
            msg.pop("_turn_context", None)
