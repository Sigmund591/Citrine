"""Reconnect presentation is derived, lossless, and independent of socket lifetime."""
import asyncio
import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

from src.web.bridge import WebUIBridge
from src.web.reconstruction import reconstruct_turns_from_events


def scenario():
    bridge = WebUIBridge()
    queue = bridge.subscribe()
    bridge._put({"type": "user_message", "turn_number": 1, "content": "inspect"})
    bridge.prepare_turn(1)
    bridge.stream_begin("Thinking", "thinking", "dim")
    bridge.stream_chunk("partial thought")
    bridge.create_streaming_terminal("read", "read_file", "a.py")
    bridge.stream_to_terminal("read", "full stdout\n")
    bridge.print_tool_call("read_file", "a.py", "success", "read")
    bridge.request_tool_approval("edit", "custom_mcp", "a.py", {"nested": {"value": 1}}, "-old\n+new")
    bridge.update_status(state="Awaiting approval: custom_mcp", tps=12, ctx_pct=23)
    bridge.update_tool_budget(2, 15)
    bridge.set_turn("turn_1", "review")
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    return bridge, events


def test_snapshot_atomic_boundary_and_partial_payload():
    bridge, _ = scenario()
    queue, snapshot = bridge.subscribe_with_snapshot()
    assert queue.empty()
    blocks = snapshot["turns"][0]["workGroup"]["blocks"]
    assert blocks[0]["content"] == "partial thought"
    assert not blocks[0]["finalized"]
    assert blocks[1]["stdout"] == "full stdout\n"
    assert blocks[2]["approval"] == {
        "arguments": {"nested": {"value": 1}}, "decision": "pending", "diff": "-old\n+new",
    }
    bridge.stream_to_terminal("read", "after snapshot")
    assert queue.get_nowait()["seq"] == snapshot["seq"] + 1
    assert blocks[1]["stdout"] == "full stdout\n", "snapshot must not alias live state"
    snapshot["turns"].clear()
    assert bridge.snapshot()["turns"]


@pytest.mark.asyncio
async def test_resolution_and_cancellation_are_broadcast_and_clear_pending():
    bridge, _ = scenario()
    queue, _ = bridge.subscribe_with_snapshot()
    assert bridge.resolve_approval("edit", "approve")
    assert queue.get_nowait()["type"] == "approval_resolved"
    assert not bridge.resolve_approval("edit", "reject"), "first decision wins"
    assert await bridge.wait_for_approval("edit") == "approve"
    assert bridge.snapshot()["turns"][0]["workGroup"]["blocks"][-1]["approval"]["decision"] == "approved"
    bridge.request_tool_approval("cancel", "custom_mcp", "target", {})
    task = asyncio.create_task(bridge.wait_for_approval("cancel"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bridge.snapshot()["turns"][0]["workGroup"]["blocks"][-1]["approval"]["decision"] == "rejected"
    assert not bridge._pending_approvals


def test_no_unconsumed_legacy_queue_and_compact_snapshot():
    bridge = WebUIBridge()
    bridge.prepare_turn(1)
    bridge.stream_begin("Thinking", "thinking")
    for _ in range(1000):
        bridge.stream_chunk("x")
    assert not hasattr(bridge, "_queue")
    assert not hasattr(bridge, "drain")
    assert not bridge._subscribers
    snapshot = bridge.snapshot()
    assert len(snapshot["turns"][0]["workGroup"]["blocks"]) == 1
    assert snapshot["seq"] == 1002


@pytest.mark.parametrize("encoded", [False, True])
def test_reconstruction_unwraps_dispatch_without_inventing_approval(encoded):
    arguments = {"path": "a.py", "content": "new"}
    turns = reconstruct_turns_from_events([
        {"turn": 1, "kind": "assistant", "tool_calls": [{"id": "x", "function": {
            "name": "call_tool", "arguments": json.dumps({"name": "write_file", "arguments": json.dumps(arguments) if encoded else arguments}),
        }}]},
    ])
    tool = turns[0]["workGroup"]["blocks"][0]
    assert tool["name"] == "write_file"
    assert "a.py" in tool["target"]
    assert "approval" not in tool, "persisted calls cannot prove that policy requested approval"


@pytest.mark.asyncio
async def test_handshake_captures_before_send_and_queues_only_new_events(monkeypatch):
    from src.web import state, ws_handler
    from src.web.session import WebSession
    from tests.web.test_shutdown_barrier import Socket

    bridge, _ = scenario()
    session = WebSession.__new__(WebSession)
    session.session_id = "snapshot_boundary"
    session.bridge = bridge
    session.kernel = cast(Any, SimpleNamespace(config={}, backend="mock"))
    session.disabled_tools = session.disabled_skills = set()
    session._initialization_task = None
    session._active_task = asyncio.create_task(asyncio.Event().wait())
    session.closing_event = asyncio.Event()
    monkeypatch.setitem(state.ACTIVE_SESSIONS, session.session_id, session)
    monkeypatch.setattr(ws_handler, "get_system_info", lambda *a: {})
    monkeypatch.setattr(ws_handler, "get_memory_metrics", lambda *a: {})
    socket = Socket()
    original_send = socket.send_json

    async def send(event):
        if event["type"] == "session_init":
            bridge.stream_to_terminal("read", "racing stdout")
        await original_send(event)

    socket.send_json = send
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    try:
        await asyncio.wait_for(socket.initialized.wait(), 1)
        await asyncio.sleep(0)
        init = socket.sent[0]
        assert init["turns"][0]["workGroup"]["blocks"][1]["stdout"] == "full stdout\n"
        subsequent = [e for e in socket.sent[1:] if "seq" in e]
        assert subsequent[0]["seq"] == init["seq"] + 1
        assert subsequent[0]["text"] == "racing stdout"
    finally:
        endpoint.cancel()
        session._active_task.cancel()
        await asyncio.gather(endpoint, session._active_task, return_exceptions=True)
        state.ACTIVE_SESSIONS.pop(session.session_id, None)


if __name__ == "__main__":
    # Consumed by the frontend parity test: one workload, two projections.
    bridge, events = scenario()
    partial = bridge.snapshot()
    queue = bridge.subscribe()
    bridge.resolve_approval("edit", "reject")
    bridge.present_turn_response("Finished", "Citrine", ["Continue"])
    bridge._put({"type": "turn_complete"})
    while not queue.empty():
        events.append(queue.get_nowait())
    print(json.dumps({"events": events, "partial": partial, "snapshot": bridge.snapshot()}))
