# Citrine v0.2.0
# src/agents/session_log.py
# Purpose: LLM-payload projection pipeline for session logs.
# Primary: SessionLog (extends src.core.schemas.SessionLog with to_request)

from typing import Any

from src.core.schemas import SessionLog as _BaseSessionLog, TurnEvent  # noqa: F401 — re-export


class SessionLog(_BaseSessionLog):
    """Extends the pure-data SessionLog with the LLM projection pipeline.

    Adds to_request() and its internal helpers (_project_to_messages,
    _stamp_metadata, _auto_frame_large_payloads, _cleanup_internal_fields)
    which depend on src.agents.history and src.utils — imports that the
    base class in src.core.schemas deliberately avoids.
    """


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
             anything appended afterwards (ephemeral notices) must be small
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
                    "_kind": "notice",
                },
            )

        self._stamp_metadata(payload)
        self._auto_frame_large_payloads(payload, payload_token_threshold)

        self._cleanup_internal_fields(payload)

        return payload

    def _project_to_messages(self) -> list[dict]:
        """Convert each TurnEvent into its base Litellm message dict.

        One message per event, same order, no metadata stamping and no
        auto-framing yet. Each message is tagged with a transient `_kind`
        field (and `_elapsed_ms`/`_turn` for tool messages) so the later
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
                    "_elapsed_ms": e.elapsed_ms,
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
        """Wrap tool content in `<tool_result>` tags and prepend `<execution_metrics>` if elapsed_ms is present.
        User, notice, and assistant messages carry no stamp and are left untouched."""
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

