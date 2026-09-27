# Citrine v0.5.0
# web/bridge.py
# Purpose: WebSocket UI Bridge — implements AgentUIBridge by pushing JSON
#          events into an asyncio.Queue for the WebSocket endpoint to drain.
#

import asyncio
import logging
from typing import List, Optional

logger = logging.getLogger("citrine.web.bridge")



class WebUIBridge:
    """Implements the AgentUIBridge protocol for a WebSocket-based frontend.

    Every semantic call from the agent layer is translated into a JSON-
    serialisable dict and placed onto an asyncio.Queue.  The WebSocket
    handler drains this queue and forwards each event to the browser.

    Thread-safety: the agent's ``run_loop`` executes in an asyncio task
    (not a separate OS thread like Textual's ``@work(thread=True)``), so
    plain ``asyncio.Queue`` is sufficient — no ``call_from_thread`` dance.
    """

    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict] = asyncio.Queue()
        self._subscribers: set[asyncio.Queue[dict]] = set()
        self._prev_status: str = "Idle"
        self._pending_approvals: dict[str, asyncio.Event] = {}
        self._approval_decisions: dict[str, str] = {}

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
        """Non-blocking enqueue to main queue and all active subscribers.
        Safe from both sync and async callers because put_nowait never blocks."""
        self._queue.put_nowait(event)
        for q in list(self._subscribers):
            q.put_nowait(event)

    async def drain(self) -> dict:
        """Block until the next event is available (called by server.py)."""
        return await self._queue.get()

    def drain_nowait(self) -> dict | None:
        """Return the next event or None (non-blocking)."""
        try:
            return self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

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

    def update_status(self, state: Optional[str] = None, tps: Optional[float] = None, ctx_pct: Optional[float] = None) -> None:
        event: dict = {"type": "status"}
        if state is not None:
            event["state"] = state
            self._prev_status = state
        if tps is not None:
            event["tps"] = round(tps, 1)
        if ctx_pct is not None:
            event["ctx_pct"] = round(ctx_pct, 1)
        self._put(event)

    def set_turn(self, turn_id: str, skill: str) -> None:
        self._put({"type": "set_turn", "turn_id": turn_id, "skill": skill})

    def update_tool_budget(self, used: int, total: int) -> None:
        self._put({"type": "tool_budget", "used": used, "total": total})

    # ── Turn lifecycle ───────────────────────────────────────────────────

    def prepare_turn(self, turn_number: int = 0) -> None:
        self._put({"type": "turn_start", "turn_number": turn_number})

    def present_turn_response(self, content: str, title: str = "Agent", next_steps: Optional[List[str]] = None) -> None:
        self._put({
            "type": "turn_response",
            "content": content,
            "title": title,
            "next_steps": next_steps or [],
        })

    # ── Telemetry ────────────────────────────────────────────────────────

    def print_simple_telemetry(self, telemetry: dict) -> None:
        self._put({"type": "telemetry", "telemetry": telemetry})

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
    ) -> None:
        self._put({
            "type": "tool_end",
            "name": tool_name,
            "target": target,
            "status": status,
            "tool_call_id": tool_call_id,
        })

    # ── Directory tree ───────────────────────────────────────────────────

    def print_directory_tree(self, path: str, content: str) -> None:
        self._put({"type": "directory_tree", "path": path, "content": content})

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

    async def wait_for_approval(self, tool_call_id: str) -> str:
        """Block until the user approves or rejects."""
        event = self._pending_approvals.get(tool_call_id)
        if not event:
            return "reject"
        try:
            await event.wait()
            return self._approval_decisions.get(tool_call_id, "reject")
        finally:
            self._pending_approvals.pop(tool_call_id, None)
            self._approval_decisions.pop(tool_call_id, None)

    def resolve_approval(self, tool_call_id: str, decision: str = "reject") -> bool:
        """Resolve a pending approval request with 'approve' or 'reject'."""
        event = self._pending_approvals.get(tool_call_id)
        if not event:
            logger.warning(
                "Attempted to resolve approval for non-pending tool_call_id: %s",
                tool_call_id,
            )
            return False

        norm_decision = decision.strip().lower() if isinstance(decision, str) else ""
        if norm_decision != "approve":
            norm_decision = "reject"

        self._approval_decisions[tool_call_id] = norm_decision
        event.set()
        return True
