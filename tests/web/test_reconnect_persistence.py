"""Real localhost WebSocket frames; deterministic agent, no model or tool I/O."""

import asyncio
import json
import socket
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
import uvicorn
from fastapi import FastAPI
from websockets.asyncio.client import connect

from src.agents.hitl import ToolApprovalGate
from src.agents.session_log import SessionLog
from src.agents.turn_budget import TurnBudget
from src.memory import rollback as memory_rollback
from src.web import session_store, state, ws_handler
from src.web.bridge import WebUIBridge
from src.web.session import WebSession


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["approve", "reject"])
@pytest.mark.parametrize("detach_before_completion", [True, False])
async def test_raw_websocket_busy_approval_diff_and_disk_reconnect(
    tmp_path, monkeypatch, decision, detach_before_completion,
):
    from src.web import session as session_module

    monkeypatch.setattr(state, "ACTIVE_SESSIONS", {})
    monkeypatch.setattr(ws_handler, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(state, "SERVER_CLOSING", False)
    monkeypatch.setattr(ws_handler, "get_system_info", lambda *a: {})
    monkeypatch.setattr(ws_handler, "get_memory_metrics", lambda *a: {})
    monkeypatch.setattr(session_module, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr(session_module.checkpoint_mgr, "create_checkpoint", Mock())
    from src.tools.builtin import file_ops
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new"
    monkeypatch.setattr(file_ops, "preview_file_operation", lambda *a: (diff, None))
    partial_ready, request_gate, approval_ready, finish = (asyncio.Event() for _ in range(4))
    created = []

    class MockRuntime(WebSession):
        def __init__(self, session_id=None):
            self.session_id = session_id or "raw_reconnect"
            self.bridge = WebUIBridge()
            self.llm = cast(Any, SimpleNamespace(config={}, backend="mock"))
            self.disabled_tools = self.disabled_skills = set()
            self.tool_registry = cast(Any, SimpleNamespace(disabled_tools=set()))
            self._active_task = self._initialization_task = self._shutdown_task = None
            self.closing_event = asyncio.Event()
            self._active_mode = "agent"
            self.prompt_builder = cast(Any, None)
            self.scribe = cast(
                Any,
                SimpleNamespace(
                    session_dir=tmp_path / ".citrine" / "sessions" / self.session_id,
                    consolidate=lambda: None,
                ),
            )
            self.scribe.turns_dir = self.scribe.session_dir / "turns"
            created.append(self)

        async def initialize(self):
            self.session_log = session_store.load_session_log(tmp_path, self.session_id) or SessionLog()
            self.turn_count = max((e.turn for e in self.session_log.events), default=1)
            self.bridge.seed(self.session_log.events, session_store.load_presentation_snapshot(
                tmp_path, self.session_id, self.session_log,
            ))
            self.agent = cast(Any, SimpleNamespace(execute_turn=self.execute_mock_turn))

        async def execute_mock_turn(self, **kwargs):
            bridge = self.bridge
            bridge.prepare_turn(1)
            bridge.stream_begin("Thinking", "thinking", "dim")
            bridge.stream_chunk("partial thought")
            partial_ready.set()
            await request_gate.wait()
            bridge.stream_chunk(" completed")
            bridge.stream_finalize()
            bridge.create_streaming_terminal("edit", "write_file", "a.py")
            bridge.stream_to_terminal("edit", "unarchived stdout\n")
            gate = ToolApprovalGate(bridge)
            decision = await gate.request_and_wait_approval(
                "edit", "write_file", "a.py", {"path": "a.py", "content": "new"},
                TurnBudget(tools_used=1, soft_limit=15),
            )
            approval_ready.set()
            await finish.wait()
            if decision.approved:
                bridge.stream_to_terminal("edit", "write completed\n")
                bridge.print_tool_call("write_file", "a.py", "success", "edit")
            bridge.present_turn_response("Finished", "Citrine", ["Next"])
            # The mock archives only canonical messages, deliberately NOT stdout or approval.
            self.session_log.append("assistant", "Finished", "2026-09-27", 1)
            assert self.scribe is not None
            turn_dir = self.scribe.turns_dir / "turn_001"
            turn_dir.mkdir(parents=True, exist_ok=True)
            (turn_dir / "chat_history.json").write_text(json.dumps(self.session_log.to_disk()))

    monkeypatch.setattr(ws_handler, "WebSession", MockRuntime)
    app = FastAPI()
    app.websocket("/ws")(ws_handler.websocket_endpoint)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    address = f"ws://127.0.0.1:{listener.getsockname()[1]}/ws?session_id=raw_reconnect"
    started = asyncio.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            started.set()

    server = Server(uvicorn.Config(app, log_level="error", lifespan="off", ws="websockets-sansio"))
    serving = asyncio.create_task(server.serve(sockets=[listener]))

    async def receive(ws, kind):
        async with asyncio.timeout(3):
            while True:
                event = json.loads(await ws.recv())
                if event["type"] == kind:
                    return event

    try:
        await asyncio.wait_for(started.wait(), 3)
        async with connect(address) as first:
            await receive(first, "session_init")
            await first.send(json.dumps({"type": "user_message", "content": "edit a.py"}))
            await receive(first, "chunk")
        runtime = created[0]
        assert runtime.is_busy
        assert state.ACTIVE_SESSIONS[runtime.session_id] is runtime
        async with connect(address) as second:
            partial = await receive(second, "session_init")
            assert partial["is_busy"]
            assert partial["turns"][0]["workGroup"]["blocks"][0]["content"] == "partial thought"
            request_gate.set()
            request = await receive(second, "approval_request")
            assert request["diff"] == diff
        async with connect(address) as third:
            pending = await receive(third, "session_init")
            tool = pending["turns"][0]["workGroup"]["blocks"][-1]
            assert tool["approval"] == {"arguments": {"path": "a.py", "content": "new"}, "decision": "pending", "diff": diff}
            assert tool["stdout"] == "unarchived stdout\n"
            async with connect(address) as observer:
                await receive(observer, "session_init")
                await third.send(json.dumps({"type": "approval_response", "tool_call_id": "edit", "decision": decision}))
                resolved = await receive(third, "approval_resolved")
                assert await receive(observer, "approval_resolved") == resolved
                assert resolved["seq"] > pending["seq"]
                await asyncio.wait_for(approval_ready.wait(), 3)
            active_task = runtime._active_task
            if not detach_before_completion:
                finish.set()
                await receive(third, "turn_complete")
        finish.set()
        await asyncio.wait_for(active_task, 3)
        # Allow the done callback/transport cleanup to release the registry entry.
        if runtime.bridge._subscribers:
            await asyncio.wait_for(asyncio.gather(*[
                task for task in server.server_state.tasks
            ]), 3)
        await asyncio.sleep(0)
        assert runtime.session_id not in state.ACTIVE_SESSIONS
        expected = runtime.bridge.snapshot()
        canonical = runtime.session_log.to_disk()
        assert "unarchived stdout" not in json.dumps(canonical)
        assert session_store.load_session_history(tmp_path, runtime.session_id) == expected["turns"]
        async with connect(address) as restored:
            snapshot = await receive(restored, "session_init")
            assert len(created) == 2, "completed runtime was retained instead of reloaded"
            assert not snapshot["is_busy"]
            for key, value in expected.items():
                assert snapshot[key] == value
            tool = snapshot["turns"][0]["workGroup"]["blocks"][-1]
            assert tool["approval"]["decision"] == ("approved" if decision == "approve" else "rejected")
            assert tool["approval"]["diff"] == diff
            assert tool["status"] == ("success" if decision == "approve" else "error")
            assert created[-1].session_log.to_disk() == canonical
    finally:
        request_gate.set()
        finish.set()
        for runtime in created:
            runtime.abort()
        await asyncio.gather(*[r._active_task for r in created if r._active_task], return_exceptions=True)
        server.should_exit = True
        await asyncio.wait_for(serving, 5)
        listener.close()
        state.ACTIVE_SESSIONS.clear()


def test_snapshot_cache_atomic_stale_corrupt_and_delete(tmp_path, monkeypatch):
    log = SessionLog()
    log.append("user", "hello", "now", 1)
    directory = tmp_path / ".citrine" / "sessions" / "cache"
    directory.mkdir(parents=True)
    bridge = WebUIBridge()
    bridge.seed(log.events)
    snapshot = bridge.snapshot()
    session_store.save_presentation_snapshot(tmp_path, "cache", log, snapshot)
    assert session_store.load_presentation_snapshot(tmp_path, "cache", log) == snapshot
    original = (directory / "presentation.json").read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(session_store.os, "replace", Mock(side_effect=OSError("disk failure")))
        with pytest.raises(OSError, match="disk failure"):
            session_store.save_presentation_snapshot(tmp_path, "cache", log, snapshot)
    assert (directory / "presentation.json").read_bytes() == original
    assert list(directory.iterdir()) == [directory / "presentation.json"]
    log.append("assistant", "changed elsewhere", "now", 1)
    assert session_store.load_presentation_snapshot(tmp_path, "cache", log) is None
    (directory / "presentation.json").write_text("broken")
    assert session_store.load_presentation_snapshot(tmp_path, "cache", log) is None
    assert session_store.delete_session(tmp_path, "cache")
    with pytest.raises(FileNotFoundError):
        session_store.save_presentation_snapshot(tmp_path, "cache", log, snapshot)
    assert not directory.exists()


def test_offline_rollback_preserves_surviving_presentation(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_rollback.checkpoint_mgr, "rollback_to_checkpoint", lambda *a: [])
    log = SessionLog()
    bridge = WebUIBridge()
    directory = tmp_path / ".citrine" / "sessions" / "rollback"
    for number in (1, 2):
        log.append("user", f"turn {number}", "now", number)
        bridge._put({"type": "user_message", "turn_number": number, "content": f"turn {number}"})
        bridge.create_streaming_terminal(str(number), "read_file", "a.py")
        bridge.stream_to_terminal(str(number), "stdout missing from canonical log")
        bridge.present_turn_response("done")
        bridge._put({"type": "turn_complete"})
        turn_dir = directory / "turns" / f"turn_{number:03}"
        turn_dir.mkdir(parents=True)
        (turn_dir / "chat_history.json").write_text(json.dumps(log.to_disk()))
    session_store.save_presentation_snapshot(tmp_path, "rollback", log, bridge.snapshot())
    result = session_store.rollback_session(tmp_path, "rollback", 2)
    assert result["turns"] == bridge.snapshot()["turns"][:1]
    assert session_store.load_session_history(tmp_path, "rollback") == result["turns"]
    assert session_store.rollback_session(tmp_path, "rollback", 1)["turns"] == []
    assert session_store.load_session_history(tmp_path, "rollback") == []
    snapshot = session_store.load_presentation_snapshot(tmp_path, "rollback", SessionLog())
    assert snapshot is not None
    assert snapshot["turns"] == []


def test_more_than_eight_detached_sessions_are_persisted_not_retained(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "ACTIVE_SESSIONS", {})
    snapshots = {}
    for number in range(10):
        runtime = WebSession.__new__(WebSession)
        runtime.session_id = f"persisted_{number}"
        runtime.bridge = WebUIBridge()
        runtime.session_log = SessionLog()
        runtime.session_log.append("user", "work", "now", 1)
        runtime.bridge.seed(runtime.session_log.events)
        runtime.bridge.create_streaming_terminal("read", "read_file", "a.py")
        runtime.bridge.stream_to_terminal("read", f"full stdout {number}")
        runtime._active_task = None
        runtime.closing_event = asyncio.Event()
        directory = tmp_path / ".citrine" / "sessions" / runtime.session_id
        directory.mkdir(parents=True)
        runtime.scribe = cast(Any, SimpleNamespace(session_dir=directory))
        state.ACTIVE_SESSIONS[runtime.session_id] = runtime
        snapshots[runtime.session_id] = (runtime.session_log, runtime.bridge.snapshot())
        runtime.release_if_idle()
        assert not state.ACTIVE_SESSIONS
    for session_id, (log, snapshot) in snapshots.items():
        assert session_store.load_presentation_snapshot(tmp_path, session_id, log) == snapshot


def test_failed_snapshot_write_does_not_evict_only_lossless_copy(tmp_path, monkeypatch):
    runtime = WebSession.__new__(WebSession)
    runtime.session_id = "disk_failure"
    runtime.bridge = WebUIBridge()
    runtime.session_log = SessionLog()
    runtime._active_task = None
    runtime.closing_event = asyncio.Event()
    directory = tmp_path / ".citrine" / "sessions" / runtime.session_id
    directory.mkdir(parents=True)
    runtime.scribe = cast(Any, SimpleNamespace(session_dir=directory))
    monkeypatch.setattr(state, "ACTIVE_SESSIONS", {runtime.session_id: runtime})
    monkeypatch.setattr(session_store, "save_presentation_snapshot", Mock(side_effect=OSError("full")))
    with pytest.raises(OSError, match="full"):
        runtime.release_if_idle()
    assert state.ACTIVE_SESSIONS[runtime.session_id] is runtime
