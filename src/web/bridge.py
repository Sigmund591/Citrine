# Citrine
# src/web/bridge.py
# Purpose: Session-local presentation projection and sequenced socket fan-out.
# Does NOT own: canonical persisted history, approval policy, session retention.
#

from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from typing import Any

from src.core.schemas import ApprovalDecision, normalize_approval_decision
from src.core.telemetry import calculate_metrics
from src.web.reconstruction import PresentationSnapshot, reconstruct_turns_from_events

logger = logging.getLogger("citrine.web.bridge")



class WebUIBridge:
    """Implements the AgentUIBridge protocol for a WebSocket-based frontend.

    Every semantic call updates the compact derived presentation and is sent
    to current socket subscribers. Detached sessions retain no event backlog.
    Approval policy and actual request payloads come from ToolApprovalGate.

    Thread-safety: the agent's ``run_loop`` executes in an asyncio task
    (not a separate OS thread like Textual's ``@work(thread=True)``), so
    plain ``asyncio.Queue`` is sufficient — no ``call_from_thread`` dance.
    """

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict]] = set()
        self._prev_status: str = "Idle"
        self._pending_approvals: dict[str, asyncio.Event] = {}
        self._approval_decisions: dict[str, str | ApprovalDecision] = {}
        self._presentation = PresentationSnapshot()
        self._seq = 0
        self._seeded = False

    def seed(self, events: list, snapshot: dict | None = None) -> None:
        """Restore a validated derived snapshot, or project legacy history once."""
        if self._seeded or self._seq:
            raise RuntimeError("Presentation already initialized")
        if snapshot is None:
            self._presentation.turns = reconstruct_turns_from_events(events)
        else:
            snapshot = deepcopy(snapshot)
            self._presentation.turns = snapshot["turns"]
            self._presentation.status = snapshot["status"]
            self._presentation.tool_budget = snapshot["tool_budget"]
            self._presentation.skill = snapshot["skill"]
            self._seq = snapshot["seq"]
        self._seeded = True

    def snapshot(self) -> dict:
        """An isolated presentation value, not a replay queue or SessionLog."""
        return deepcopy({
            "seq": self._seq,
            "turns": self._presentation.turns,
            "status": self._presentation.status,
            "tool_budget": self._presentation.tool_budget,
            "skill": self._presentation.skill,
        })

    def subscribe_with_snapshot(self) -> tuple[asyncio.Queue[dict], dict]:
        """No await: subscription and capture share one event-loop boundary.

        Every event subsequently queued has seq > snapshot.seq. No event
        history is buffered when there are no subscribers.
        """
        snapshot = self.snapshot()
        return self.subscribe(), snapshot

    def subscribe(self) -> asyncio.Queue[dict]:
        """Subscribe a new WebSocket connection to receive events in real-time."""
        q: asyncio.Queue[dict] = asyncio.Queue()
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict]) -> None:
        """Unsubscribe a WebSocket connection when it disconnects."""
        self._subscribers.discard(q)

    # ── Internal helpers ─────────────────────────────────────────────────

    def _put(self, event: dict) -> None:
        """Project then publish synchronously; only sockets own event queues."""
        event = deepcopy(event)
        self._presentation.apply(event)
        self._seq += 1
        event["seq"] = self._seq
        for q in tuple(self._subscribers):
            q.put_nowait(deepcopy(event))

    # ── Notifications ────────────────────────────────────────────────────

    def info(self, msg: str) -> None:
        self._put({"type": "notice", "text": msg, "level": "info"})

    def warn(self, msg: str) -> None:
        self._put({"type": "notice", "text": msg, "level": "warning"})

    def error(self, msg: str) -> None:
        self._put({"type": "notice", "text": msg, "level": "error"})

    def clear_timeline(self) -> None:
        """Signal the frontend to clear its visual timeline."""
        self._put({"type": "clear_timeline"})

    def toggle_sidebar(self) -> None:
        """Signal the frontend to toggle the session sidebar."""
        self._put({"type": "toggle_sidebar"})

    # ── Status updates ───────────────────────────────────────────────────

    def update_status(
        self,
        state: str | None = None,
        tps: float | None = None,
        ctx_pct: float | None = None,
        memory: dict[str, Any] | None = None,
    ) -> None:
        event: dict[str, Any] = {"type": "status"}
        if state is not None:
            event["state"] = state
            self._prev_status = state
        if tps is not None:
            event["tps"] = round(tps, 1)
        if ctx_pct is not None:
            event["ctx_pct"] = round(ctx_pct, 1)
        if memory is not None:
            event["memory"] = memory
        self._put(event)

    def set_turn(self, turn_id: str, skill: str) -> None:
        self._put({"type": "set_turn", "turn_id": turn_id, "skill": skill})

    def update_tool_budget(self, used: int, total: int) -> None:
        self._put({"type": "tool_budget", "used": used, "total": total})

    # ── Turn lifecycle ───────────────────────────────────────────────────

    def prepare_turn(self, turn_number: int = 0) -> None:
        self._put({"type": "turn_start", "turn_number": turn_number})

    def present_turn_response(
        self,
        content: str,
        title: str = "Agent",
        next_steps: list[str] | None = None,
        telemetry: dict | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "type": "turn_response",
            "content": content,
            "title": title,
            "next_steps": next_steps or [],
        }
        if telemetry:
            event["telemetry"] = telemetry
            if "tps" in telemetry and telemetry["tps"] is not None:
                event["tps"] = round(float(telemetry["tps"]), 1)
        self._put(event)

    # ── Telemetry ────────────────────────────────────────────────────────

    def print_simple_telemetry(self, telemetry: dict) -> None:
        self._put({"type": "telemetry", "telemetry": telemetry})
        context_limit = telemetry.get("context_limit") or 0
        if context_limit > 0:
            metrics = calculate_metrics(
                0.0, telemetry.get("prompt_tokens") or 0, 0, context_limit
            )
            # calculate_metrics returns a 0-1 ratio; the web status bar expects percent.
            self.update_status(ctx_pct=metrics["context_filled_pct"] * 100)

    # ── Tool terminals ───────────────────────────────────────────────────

    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        self._put({
            "type": "tool_start",
            "tool_call_id": tool_call_id,
            "name": tool_name,
            "target": target,
        })

    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        self._put({
            "type": "tool_stdout",
            "tool_call_id": tool_call_id,
            "text": text,
        })

    def print_tool_call(
        self,
        tool_name: str,
        target: str,
        status: str = "success",
        tool_call_id: str = "",
        tps: float | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "type": "tool_end",
            "name": tool_name,
            "target": target,
            "status": status,
            "tool_call_id": tool_call_id,
        }
        if tps is not None:
            event["tps"] = round(float(tps), 1)
        if elapsed_ms is not None:
            event["elapsed_ms"] = elapsed_ms
        self._put(event)

    # ── Streaming panels ─────────────────────────────────────────────────

    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None:
        self._put({"type": "block_start", "title": title, "kind": kind, "style": style})

    def stream_chunk(self, chunk: str) -> None:
        self._put({"type": "chunk", "text": chunk})

    def stream_finalize(self) -> None:
        self._put({"type": "block_end"})

    # ── Crash recovery ───────────────────────────────────────────────────

    def end_work_group(self) -> None:
        self._put({"type": "work_group_end"})

    # ── Status context manager ───────────────────────────────────────────

    def status(self, msg: str):
        """Mirrors UIBridgeMixin.status() — pushes/pops status events."""

        bridge = self

        class _StatusContext:
            def __init__(self, msg: str):
                self.msg = msg
                self.prev_state = bridge._prev_status

            def __enter__(self):
                bridge.update_status(state=self.msg.strip() or "Working")
                return self

            def __exit__(self, *args):
                bridge.update_status(state=self.prev_state)
                return False

        return _StatusContext(msg)

    # ── Approval gate (Human-in-the-Loop) ────────────────────────────────

    def request_tool_approval(
        self,
        tool_call_id: str,
        tool_name: str,
        target: str,
        arguments: dict,
        diff: str | None = None,
    ) -> None:
        """Emit an approval request for a gated tool and create a pending Event."""
        event = asyncio.Event()
        self._pending_approvals[tool_call_id] = event
        self._approval_decisions.pop(tool_call_id, None)
        payload: dict = {
            "type": "approval_request",
            "tool_call_id": tool_call_id,
            "name": tool_name,
            "target": target,
            "arguments": arguments,
        }
        if diff is not None:
            payload["diff"] = diff
        self._put(payload)

    async def wait_for_approval(self, tool_call_id: str) -> str | ApprovalDecision:
        """Block until the user approves or rejects."""
        event = self._pending_approvals.get(tool_call_id)
        if not event:
            return "reject"
        try:
            await event.wait()
            return self._approval_decisions.get(tool_call_id, "reject")
        finally:
            if not event.is_set():
                self.resolve_approval(tool_call_id, "reject")
            self._pending_approvals.pop(tool_call_id, None)
            self._approval_decisions.pop(tool_call_id, None)

    def resolve_approval(
        self,
        tool_call_id: str,
        decision: str | ApprovalDecision | dict[str, Any] = "reject",
    ) -> bool:
        """Resolve a pending approval request with 'approve', 'reject', or structured decision."""
        event = self._pending_approvals.get(tool_call_id)
        if not event or event.is_set():
            logger.warning(
                "Attempted to resolve approval for non-pending tool_call_id: %s",
                tool_call_id,
            )
            return False

        if isinstance(decision, str):
            norm_decision = decision.strip().lower()
            if norm_decision != "approve":
                norm_decision = "reject"
            stored_decision: str | ApprovalDecision = norm_decision
            resolved_event_decision = "approved" if norm_decision == "approve" else "rejected"
        elif isinstance(decision, dict):
            stored_decision = normalize_approval_decision(decision)
            resolved_event_decision = "approved" if stored_decision.approved else "rejected"
        else:
            stored_decision = "reject"
            resolved_event_decision = "rejected"

        self._approval_decisions[tool_call_id] = stored_decision
        event.set()
        self._put({
            "type": "approval_resolved", "tool_call_id": tool_call_id,
            "decision": resolved_event_decision,
        })
        return True

