"""Deterministic shutdown races: no network, LLM, or workspace writes."""

import asyncio
from contextlib import suppress
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException, WebSocketDisconnect

from src.web import api_router, server, state, ws_handler
from src.web.bridge import WebUIBridge
from src.web.session import WebSession


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    monkeypatch.setattr(state, "ACTIVE_SESSIONS", {})
    monkeypatch.setattr(api_router, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(ws_handler, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(server, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(state, "DELETED_SESSION_IDS", set(), raising=False)
    monkeypatch.setattr(state, "DELETION_TASKS", {}, raising=False)
    monkeypatch.setattr(state, "SERVER_CLOSING", False, raising=False)
    monkeypatch.setattr(ws_handler, "get_system_info", lambda *args: {})
    monkeypatch.setattr(ws_handler, "get_memory_metrics", lambda *args: {})


@pytest.fixture
def session(tmp_path):
    # Bypass the real constructor: registry discovery and LLM adapter boot are unrelated.
    sess = WebSession.__new__(WebSession)
    sess.session_id = "test_shutdown_barrier"
    sess.bridge = WebUIBridge()
    sess.llm = cast(Any, SimpleNamespace(config={}, backend="mock"))
    sess.disabled_tools = set()
    sess.disabled_skills = set()
    sess._active_task = None
    sess._initialization_task = None
    sess._shutdown_task = None
    sess.closing_event = asyncio.Event()
    sess._active_mode = "agent"
    sess.turn_count = 1
    from src.agents.session_log import SessionLog
    sess.session_log = SessionLog()
    sess.session_log.append("user", "work", "2026-09-27", 1)
    sess.scribe = Mock()
    sess.scribe.session_dir = tmp_path / ".citrine" / "sessions" / sess.session_id
    sess.scribe.turns_dir = sess.scribe.session_dir / "turns"
    sess.tool_registry = cast(Any, SimpleNamespace(shutdown=AsyncMock()))
    sess.agent = cast(Any, AsyncMock())
    return sess


class Socket:
    def __init__(self, fail_send=False):
        self.headers = {}
        self.incoming = asyncio.Queue()
        self.sent = []
        self.initialized = asyncio.Event()
        self.reader_stopped = asyncio.Event()
        self.fail_send = fail_send
        self.closed = []

    async def accept(self):
        pass

    async def send_json(self, event):
        if self.fail_send and event["type"] != "session_init":
            raise WebSocketDisconnect()
        self.sent.append(event)
        if event["type"] == "session_init":
            self.initialized.set()

    async def receive_json(self):
        try:
            value = await self.incoming.get()
            if isinstance(value, Exception):
                raise value
            return value
        finally:
            self.reader_stopped.set()

    async def close(self, code=1000):
        self.closed.append(code)


async def start_finalizing_turn(session):
    started, finalizing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def turn():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            finalizing.set()
            await release.wait()
            session.scribe.session_dir.mkdir(parents=True, exist_ok=True)
            (session.scribe.session_dir / "finalized.txt").write_text("saved")

    task = asyncio.create_task(turn())
    session._active_task = task
    await started.wait()
    return task, finalizing, release


async def settle(task):
    with suppress(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_abort_retains_task_until_finalization(session):
    task, finalizing, release = await start_finalizing_turn(session)
    try:
        session.abort()
        await finalizing.wait()
        assert session._active_task is task
        assert session.is_busy
        session.abort()  # A second click must not cancel the finally block.
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()
        await settle(task)


@pytest.mark.asyncio
async def test_shutdown_is_a_shared_cancellation_barrier(session):
    task, finalizing, release = await start_finalizing_turn(session)
    first = asyncio.create_task(session.shutdown())
    second = None
    try:
        await finalizing.wait()
        second = asyncio.create_task(session.shutdown())
        await asyncio.sleep(0)
        assert not first.done(), "shutdown returned before turn finalization"
        assert not second.done()
        session.scribe.consolidate.assert_not_called()
        first.cancel()  # Cancelling one waiter must not cancel shared cleanup.
        await settle(first)
        release.set()
        await second
        assert task.done()
        session.scribe.consolidate.assert_called_once()
        session.tool_registry.shutdown.assert_not_awaited()
    finally:
        release.set()
        await settle(task)
        await settle(first)
        if second:
            await settle(second)


@pytest.mark.asyncio
async def test_delete_waits_for_writes_keeps_closing_session_and_rejects_reconnect(session, tmp_path, monkeypatch):
    state.ACTIVE_SESSIONS[session.session_id] = session
    monkeypatch.setattr(api_router, "WORKSPACE_ROOT", tmp_path)
    constructor = Mock(side_effect=AssertionError("deleted session was recreated"))
    monkeypatch.setattr(ws_handler, "WebSession", constructor)
    task, finalizing, release = await start_finalizing_turn(session)
    deletion = asyncio.create_task(api_router.api_delete_session(session.session_id))
    try:
        await finalizing.wait()
        assert state.ACTIVE_SESSIONS.get(session.session_id) is session
        assert not deletion.done()
        assert session.is_closing
        socket = Socket()
        await asyncio.wait_for(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id), 1)
        assert socket.closed == [1008]
        with pytest.raises(HTTPException) as error:
            await api_router.api_rollback_session(session.session_id, api_router.RollbackSessionRequest(turn_number=1))
        assert error.value.status_code == 409
        release.set()
        assert (await deletion)["success"]
        assert not session.scribe.session_dir.exists()
        assert session.session_id not in state.ACTIVE_SESSIONS
        stale = Socket()
        await asyncio.wait_for(ws_handler.websocket_endpoint(cast(Any, stale), session.session_id), 1)
        assert stale.closed == [1008]
        constructor.assert_not_called()
        assert not session.scribe.session_dir.exists()
    finally:
        release.set()
        await settle(task)
        await settle(deletion)


@pytest.mark.asyncio
async def test_closing_session_rejects_direct_submission(session):
    await session.shutdown()
    with pytest.raises(RuntimeError, match="closing"):
        await session.submit_message("late write")
    session.agent.execute_turn.assert_not_awaited()
    assert not session.scribe.session_dir.exists()


@pytest.mark.asyncio
async def test_drainer_failure_stops_reader_and_unsubscribes(session):
    state.ACTIVE_SESSIONS[session.session_id] = session
    socket = Socket(fail_send=True)
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    try:
        await socket.initialized.wait()
        session.bridge.info("send will fail")
        done, _ = await asyncio.wait({endpoint}, timeout=0.2)
        assert endpoint in done, "reader stayed alive after drainer failure"
        await endpoint
        assert socket.reader_stopped.is_set()
        assert not session.bridge._subscribers
        assert session.session_id not in state.ACTIVE_SESSIONS
    finally:
        endpoint.cancel()
        with suppress(asyncio.CancelledError, WebSocketDisconnect):
            await endpoint


@pytest.mark.asyncio
async def test_shutdown_closes_attached_clients_without_accepting_more_work(session):
    state.ACTIVE_SESSIONS[session.session_id] = session
    socket = Socket()
    session.submit_message = AsyncMock()
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    try:
        await socket.initialized.wait()
        await session.shutdown()
        socket.incoming.put_nowait({"type": "user_message", "content": "stale"})
        done, _ = await asyncio.wait({endpoint}, timeout=0.2)
        assert endpoint in done, "session shutdown did not close client"
        await endpoint
        assert {"type": "session_closing"} in socket.sent
        assert socket.closed
        session.submit_message.assert_not_awaited()
        assert not session.bridge._subscribers
        # DELETE owns removal while the session is closing.
        assert state.ACTIVE_SESSIONS[session.session_id] is session
    finally:
        endpoint.cancel()
        await settle(endpoint)


@pytest.mark.asyncio
async def test_lifespan_owns_shared_registry_shutdown(session, monkeypatch):
    state.ACTIVE_SESSIONS[session.session_id] = session
    monkeypatch.setattr(server.threading, "Thread", Mock())
    from src.tools.registry import registry

    shutdown = AsyncMock()
    monkeypatch.setattr(registry, "shutdown", shutdown)
    async with server.lifespan(server.app):
        shutdown.assert_not_awaited()
    shutdown.assert_awaited_once()
    session.tool_registry.shutdown.assert_not_awaited()
    assert not state.ACTIVE_SESSIONS


@pytest.mark.asyncio
async def test_cancelled_delete_request_still_deletes_after_finalization(session, tmp_path, monkeypatch):
    state.ACTIVE_SESSIONS[session.session_id] = session
    monkeypatch.setattr(api_router, "WORKSPACE_ROOT", tmp_path)
    task, finalizing, release = await start_finalizing_turn(session)
    request = asyncio.create_task(api_router.api_delete_session(session.session_id))
    try:
        await finalizing.wait()
        deletion = state.DELETION_TASKS[session.session_id]
        request.cancel()
        await settle(request)
        assert not deletion.done()
        assert state.ACTIVE_SESSIONS[session.session_id] is session
        release.set()
        assert (await deletion)["success"]
        assert not session.scribe.session_dir.exists()
        assert session.session_id not in state.ACTIVE_SESSIONS
    finally:
        release.set()
        await settle(task)
        await settle(request)


@pytest.mark.asyncio
async def test_delete_waits_for_initialization_writer(session, tmp_path, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(api_router, "WORKSPACE_ROOT", tmp_path)
    constructor = Mock(return_value=session)
    monkeypatch.setattr(ws_handler, "WebSession", constructor)

    async def initialize():
        started.set()
        await release.wait()
        session.scribe.session_dir.mkdir(parents=True, exist_ok=True)
        (session.scribe.session_dir / "initialized.txt").write_text("created")

    session.initialize = initialize
    socket = Socket()
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    deletion = None
    try:
        await started.wait()
        assert state.ACTIVE_SESSIONS[session.session_id] is session
        deletion = asyncio.create_task(api_router.api_delete_session(session.session_id))
        await asyncio.sleep(0)
        assert not deletion.done()
        stale = Socket()
        await ws_handler.websocket_endpoint(cast(Any, stale), session.session_id)
        assert stale.closed == [1008]
        release.set()
        await endpoint
        assert (await deletion)["success"]
        assert not session.scribe.session_dir.exists()
        assert not session.bridge._subscribers
        constructor.assert_called_once()
    finally:
        release.set()
        await settle(endpoint)
        if deletion:
            await settle(deletion)


@pytest.mark.asyncio
async def test_shutdown_send_and_close_failure_still_unsubscribes(session):
    state.ACTIVE_SESSIONS[session.session_id] = session
    socket = Socket(fail_send=True)
    socket.close = AsyncMock(side_effect=WebSocketDisconnect())
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    await socket.initialized.wait()
    await session.shutdown()
    with pytest.raises(WebSocketDisconnect):
        await asyncio.wait_for(endpoint, 1)
    assert not session.bridge._subscribers
    assert state.ACTIVE_SESSIONS[session.session_id] is session
    socket.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_detached_busy_session_is_removed_only_after_turn_done(session):
    state.ACTIVE_SESSIONS[session.session_id] = session
    started, release = asyncio.Event(), asyncio.Event()

    async def submit(_):
        started.set()
        await release.wait()

    session.submit_message = submit
    socket = Socket()
    endpoint = asyncio.create_task(ws_handler.websocket_endpoint(cast(Any, socket), session.session_id))
    task = None
    try:
        await socket.initialized.wait()
        socket.incoming.put_nowait({"type": "user_message", "content": "work"})
        await started.wait()
        task = session._active_task
        socket.incoming.put_nowait(WebSocketDisconnect())
        await endpoint
        assert not session.bridge._subscribers
        assert state.ACTIVE_SESSIONS[session.session_id] is session
        release.set()
        await task
        assert session.session_id not in state.ACTIVE_SESSIONS
    finally:
        release.set()
        endpoint.cancel()
        await settle(endpoint)
        if task:
            await settle(task)


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["rollback", "model", "toggle", "toggle_all"])
async def test_rest_mutations_reject_closing_session(session, operation):
    state.ACTIVE_SESSIONS[session.session_id] = session
    session.begin_close()
    calls = {
        "rollback": lambda: api_router.api_rollback_session(
            session.session_id, api_router.RollbackSessionRequest(turn_number=1)
        ),
        "model": lambda: api_router.api_select_model(
            api_router.SelectModelRequest(session_id=session.session_id, model="late")
        ),
        "toggle": lambda: api_router.api_toggle_capability(
            api_router.ToggleCapabilityRequest(
                session_id=session.session_id, kind="tool", name="late", enabled=True
            )
        ),
        "toggle_all": lambda: api_router.api_toggle_all_capabilities(
            api_router.ToggleAllCapabilitiesRequest(
                session_id=session.session_id, kind="tools", enabled=True
            )
        ),
    }
    with pytest.raises(HTTPException) as error:
        await calls[operation]()
    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_unrelated_closing_session_does_not_block_session_creation_or_home_settings(
    session, monkeypatch
):
    """An unrelated closing session must not block POST /api/sessions or Home-scoped settings."""
    from copy import deepcopy

    from src.core import config as citrine_config
    from src.tools.registry import registry

    monkeypatch.setattr(citrine_config, "_cache", deepcopy(citrine_config.raw()))
    monkeypatch.setattr(registry, "disabled_tools", set())

    state.ACTIVE_SESSIONS[session.session_id] = session
    session.begin_close()

    created = await api_router.api_create_session()
    assert created["sessionId"] and created["sessionId"] != session.session_id

    sel = await api_router.api_select_model(
        api_router.SelectModelRequest(model="home-ok:latest", backend="ollama")
    )
    assert sel["status"] == "ok"

    tog = await api_router.api_toggle_capability(
        api_router.ToggleCapabilityRequest(
            kind="tool", name="read_file", enabled=False, fanout=True
        )
    )
    assert tog["status"] == "ok"
    assert "read_file" not in session.disabled_tools

    tog_all = await api_router.api_toggle_all_capabilities(
        api_router.ToggleAllCapabilitiesRequest(kind="tools", enabled=True, fanout=True)
    )
    assert tog_all["status"] == "ok"


@pytest.mark.asyncio
async def test_lifespan_awaits_turn_before_shared_registry_shutdown(session, monkeypatch):
    state.ACTIVE_SESSIONS[session.session_id] = session
    monkeypatch.setattr(server.threading, "Thread", Mock())
    from src.tools.registry import registry

    shutdown = AsyncMock()
    monkeypatch.setattr(registry, "shutdown", shutdown)
    task, finalizing, release = await start_finalizing_turn(session)
    lifespan = server.lifespan(server.app)
    await lifespan.__aenter__()
    exiting = asyncio.create_task(lifespan.__aexit__(None, None, None))
    try:
        await finalizing.wait()
        assert not exiting.done()
        shutdown.assert_not_awaited()
        stale = Socket()
        await ws_handler.websocket_endpoint(cast(Any, stale), "fresh_session")
        assert stale.closed == [1008]
        with pytest.raises(HTTPException) as error:
            await api_router.api_create_session()
        assert error.value.status_code == 503
        release.set()
        await exiting
        shutdown.assert_awaited_once()
        assert task.done()
        assert not state.ACTIVE_SESSIONS
    finally:
        release.set()
        await settle(task)
        await settle(exiting)


@pytest.mark.asyncio
async def test_lifespan_forces_exit_when_shutdown_hangs(session, monkeypatch):
    state.ACTIVE_SESSIONS[session.session_id] = session
    monkeypatch.setattr(server.threading, "Thread", Mock())
    monkeypatch.setattr(server, "SHUTDOWN_TIMEOUT_S", 0.05)
    forced = Mock()
    monkeypatch.setattr(server, "_force_exit", forced)

    async def hang():
        await asyncio.sleep(5)

    session.shutdown = hang
    from src.tools.registry import registry

    monkeypatch.setattr(registry, "shutdown", AsyncMock())
    async with server.lifespan(server.app):
        pass
    forced.assert_called_once()
