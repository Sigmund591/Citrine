# Citrine
# src/agents/session_log.py
# Purpose: Single source of truth for in-memory session state, turn events, tool
#          event history (`SessionLog.chat_history`), and role-alternation-safe
#          request projection (`merge_consecutive_user_messages()`).
# Primary: SessionLog, merge_consecutive_user_messages

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, Self, TypedDict

import orjson
import yaml

from src.core.schemas import (
    ToolCall,
    ToolExecutionResult,
    TurnEvent,
    find_final_answer_call,
)


class _PipelineMsg(TypedDict, total=False):
    role: str
    content: str
    name: str | None
    tool_calls: list[ToolCall] | None
    tool_call_id: str | None
    _kind: Literal["user", "assistant", "tool", "system_notice"]
    _tokens: int
    _elapsed_ms: int | None
    _turn: int | None
    _turn_context: dict[str, Any] | None
    _stamped_prefix: str


def merge_consecutive_user_messages(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Collapse adjacent `role == "user"` messages into one message.

    Strict chat-template backends (Anthropic, llama.cpp Gemma templates) reject
    consecutive user-role messages. Both user turns and `<system_notice>` events
    project to `role: "user"`, so stagnation notices, tool errors, aborted turns,
    and ephemeral budget notices can otherwise land back-to-back.

    Args:
        messages: Ordered list of LiteLLM-format message dicts.

    Returns:
        New list where consecutive `role == "user"` entries are joined with
        `\\n\\n`. Input message dicts are never mutated.
    """
    merged: list[dict[str, Any]] = []
    for msg in messages:
        if (
            merged
            and merged[-1].get("role") == "user"
            and msg.get("role") == "user"
        ):
            prev_content = str(merged[-1].get("content", ""))
            curr_content = str(msg.get("content", ""))
            if prev_content and curr_content:
                combined = f"{prev_content}\n\n{curr_content}"
            else:
                combined = prev_content or curr_content
            merged[-1] = {**merged[-1], "content": combined}
        else:
            merged.append(msg)
    return merged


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

    async def format(self, tool_name: str, result: str | ToolExecutionResult) -> str:
        """Apply the archival policy to a raw tool result or ToolExecutionResult."""
        raw_text = result.result if isinstance(result, ToolExecutionResult) else result
        if len(raw_text) <= self.max_chars:
            return raw_text
        return await self.archiver(tool_name, raw_text, self.output_folder, self.max_chars)


class SessionLog:
    """Typed turn-event storage, serialization, and LLM projection pipeline.

    Manages append, disk serialization/deserialization, v1->v2 migration,
    and projecting events into Litellm request message payloads.
    """

    def __init__(self, events: list[TurnEvent] | None = None):
        self.events: list[TurnEvent] = events or []

    @property
    def latest_turn(self) -> int:
        """The turn index of the latest recorded event, or 0 if empty."""
        return self.events[-1].turn if self.events else 0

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

    def record_final_answer(
        self,
        tool_call_id: str | None,
        text: str,
        next_steps: list[str],
        timestamp: str,
        turn: int,
        tps: float | None = None,
    ) -> None:
        """Store the delivered final response exactly once.

        The response lives in the arguments of the assistant event that carries
        the final_answer call; those arguments are rewritten to the cleaned text
        and extracted next steps so the stored copy matches what the user saw.
        Free text beside the call is dropped only when it duplicates the answer
        (the streamed-prose fallback). Distinct commentary is kept.

        When no carrier event exists (a caller that never logged the call), the
        text is appended as a plain assistant event so it is never lost.
        """
        from src.agents.response_parser import extract_suggested_next_steps_and_clean

        carrier = next(
            (
                e
                for e in reversed(self.events)
                if e.kind == "assistant"
                and e.turn == turn
                and any(tc.get("id") == tool_call_id for tc in e.tool_calls or [])
            ),
            None,
        )
        call = (
            next((tc for tc in carrier.tool_calls or [] if tc.get("id") == tool_call_id), None)
            if carrier is not None
            else None
        )
        if carrier is None or call is None or find_final_answer_call([call]) is None:
            self.append("assistant", text, timestamp, turn, tps=tps)
            return

        call["function"]["arguments"] = orjson.dumps(
            {"content": text, "next_steps": next_steps}
        ).decode()
        if extract_suggested_next_steps_and_clean(carrier.content)[0].strip() == text.strip():
            carrier.content = ""
        if tps is not None:
            carrier.tps = tps

    def last_response_text(self) -> str:
        """The most recent user-visible assistant text, or "" if there is none."""
        for event in reversed(self.events):
            if event.kind == "assistant" and event.display_text.strip():
                return event.display_text
        return ""

    @property
    def approx_tokens(self) -> int:
        """Estimate total tokens across all events including per-message overhead."""
        from src.agents.history import estimate_tokens as _estimate_msg_tokens

        total = 0
        for e in self.events:
            msg: dict[str, Any] = {"content": e.content}
            if e.tool_calls:
                msg["tool_calls"] = e.tool_calls
            total += _estimate_msg_tokens(msg)
        return total

    async def append_tool_result(
        self,
        tool_name: str,
        result: str | ToolExecutionResult,
        timestamp: str,
        turn: int,
        formatter: ToolResultFormatter | None = None,
        **kwargs: Any,
    ) -> TurnEvent:
        """Append a tool event, applying the configured archival formatter first.

        This is the single entry point for persisting raw tool output. The
        formatter (if provided) decides whether the result is archived to disk
        and replaced with a compact excerpt; SessionLog stores the final form.
        Accepts either a raw string or a structured ToolExecutionResult.
        """
        if isinstance(result, ToolExecutionResult):
            raw_text = result.result
            if "unlocked_tools" not in kwargs:
                kwargs["unlocked_tools"] = result.unlocked_tools or None
            if "elapsed_ms" not in kwargs:
                kwargs["elapsed_ms"] = result.elapsed_ms
        else:
            raw_text = result

        stored_result = raw_text
        if formatter is not None:
            stored_result = await formatter.format(tool_name, raw_text)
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
        schema_version = data.get("schema_version") if isinstance(data, dict) else None
        if schema_version == 2 or (isinstance(data, dict) and "events" in data):
            from src.memory.session_store import migrate_persisted_events

            persisted = migrate_persisted_events(data)
            return cls([e.to_turn_event() for e in persisted])

        raise ValueError(f"Unknown schema format in {path}")

    @classmethod
    def _from_v1(cls, chat_history: list[dict]) -> Self:
        """Migrate v1 flat list[dict] to v2 TurnEvents."""
        from src.memory.session_store import migrate_persisted_events

        persisted = migrate_persisted_events(chat_history)
        return cls([e.to_turn_event() for e in persisted])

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
          6. `merge_consecutive_user_messages` — collapses adjacent `role == "user"`
             messages (e.g. stagnation + tool error notices) for strict chat
             templates.
          7. `_cleanup_internal_fields` — strips the transient `_kind` /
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
            notice = f"<system_notice>\n{ledger}\n</system_notice>\n\n"
            # Prepend the ledger to the first existing "user" message (the
            # pinned turn anchor `manage_context_budget` always keeps) rather
            # than inserting a standalone user message. Inserting a new
            # message here would sit between the system message and that
            # pinned first user message, producing two consecutive
            # role="user" messages — which strict chat-template backends
            # (e.g. Anthropic) reject with a role-alternation error.
            first_user_msg = next((m for m in payload if m.get("role") == "user"), None)
            if first_user_msg is not None:
                first_user_msg["content"] = f"{notice}{first_user_msg['content']}"
            else:
                insert_idx = 1 if payload and payload[0].get("role") == "system" else 0
                payload.insert(
                    insert_idx,
                    {
                        "role": "user",
                        "content": notice.strip(),
                        "_kind": "system_notice",
                    },
                )

        payload = merge_consecutive_user_messages(payload)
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
                    # Shallow-copy before popping — `turn_context` is a direct
                    # reference to the owning TurnEvent's `turn_context` dict
                    # (see `_project_to_messages`). Popping from it in-place
                    # would permanently delete "scratchpad" from the event
                    # after the first `to_request()` call, silently dropping
                    # the scratchpad notes on all later iterations
                    # within the same turn.
                    ctx = dict(turn_context)
                    sp_content = ctx.pop("scratchpad", None)
                    telemetry_yaml = yaml.dump(ctx, default_flow_style=False, sort_keys=False).strip()
                    notice = f"<system_notice>\n{telemetry_yaml}\n</system_notice>\n"
                    if sp_content:
                        notice += f"<scratchpad>\n{sp_content}\n</scratchpad>\n"
                    # Stash the notice separately instead of prepending it to
                    # `content` directly. `_auto_frame_large_payloads` wraps
                    # oversized user content in <context_document>; if the
                    # notice were already merged into `content` it would be
                    # wrapped along with it, burying the telemetry/scratchpad
                    # blocks inside the user's data payload.
                    msg["_stamped_prefix"] = notice


    def _auto_frame_large_payloads(self, payload: list[dict[str, Any]], payload_token_threshold: int) -> None:
        """Wrap oversized `user`-kind messages in a `<context_document>` block.

        Must run AFTER `_stamp_metadata` and BEFORE `manage_context_budget`
        (the `_tokens` estimate set here feeds directly into that budget
        pass, which reuses cached `_tokens` instead of re-estimating).

        Only the raw user content is wrapped — any `<system_notice>` /
        `<scratchpad>` prefix stashed by `_stamp_metadata` (in
        `_stamped_prefix`) is re-attached outside the `<context_document>`
        block so telemetry/scratchpad stay visible to the model instead
        of being buried inside the user's data payload."""
        from src.agents.history import estimate_tokens as _estimate_msg_tokens

        for msg in payload:
            if msg.get("_kind") != "user":
                continue
            prefix = msg.pop("_stamped_prefix", "")
            content = msg["content"]
            msg["content"] = f"{prefix}{content}"
            tokens = _estimate_msg_tokens(msg)
            if tokens > payload_token_threshold and "<context_document" not in content:
                framed_content = (
                    f"{prefix}<context_document>\n{content}\n</context_document>\n\n"
                    "<system_notice>\nThe user has provided a large data payload above. "
                    "Please analyze the document and fulfill any instructions provided within the text.\n</system_notice>"
                )
                msg["content"] = framed_content
                msg.pop("_tokens", None)
                _estimate_msg_tokens(msg)

    def _cleanup_internal_fields(self, payload: list[dict[str, Any]]) -> None:
        """Strip transient pipeline-only keys before the payload is returned."""
        for msg in payload:
            msg.pop("_tokens", None)
            msg.pop("_kind", None)
            msg.pop("_turn_context", None)
            msg.pop("_stamped_prefix", None)
