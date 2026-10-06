"""Deterministic web-turn isolation, with no model or provider network calls."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest

from src.core import config
import src.tools.registry as registry_module
from src.tools.builtin.dispatch_ops import call_tool
from src.tools.builtin.skill_ops import load_skill
from src.tools.registry import ToolRegistry, get_registry
from src.tools.workspace_context import WorkspaceContext, get_executor, session_scope
from src.web import session as session_module
from src.web.session import WebSession


@pytest.fixture
def isolated_runtime(monkeypatch, tmp_path):
    defaults = {
        "llm": {
            "citrine_model": "default-model", "backend": "ollama",
            "backends": {"openai": {"models": ["model-a"], "base_url": "https://example.invalid/v1"}},
        },
    }
    monkeypatch.setattr(config, "_cache", defaults)
    owner = ToolRegistry()
    owner.tool("call_tool")(call_tool)
    owner.tool("load_skill")(load_skill)

    @owner.tool("isolation_probe")
    async def probe():
        return get_executor().session_id

    monkeypatch.setattr(registry_module, "registry", owner)
    monkeypatch.setattr("src.tools.registry.registry", owner)
    monkeypatch.setattr(owner, "discover_builtin_tools", Mock())
    monkeypatch.setattr("src.tools.workspace_context._executor", None)
    executor = WorkspaceContext(tmp_path, tmp_path)
    monkeypatch.setattr(session_module, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr(session_module, "CITRINE_INSTALL_DIR", tmp_path)
    monkeypatch.setattr(session_module.checkpoint_mgr, "create_checkpoint", Mock())
    monkeypatch.setattr(WebSession, "persist_presentation", Mock())
    monkeypatch.setattr("src.web.session_store._SESSION_TITLE_CACHE", {})
    skill = tmp_path / "skills" / "probe" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nallowed-tools: isolation_probe\n---\nProbe", encoding="utf-8")
    monkeypatch.setattr(
        "src.tools.builtin.skill_ops._read_skills_manifest",
        lambda: [{"name": "probe", "path": "probe/SKILL.md"}],
    )
    return owner, executor, defaults


def test_session_clones_defaults_without_sharing_discoveries(isolated_runtime):
    owner, _, _ = isolated_runtime
    owner.disable_tool("write_file")
    owner.disable_skill("disabled-default")
    owner.unlock_tool("isolation_probe")
    a, b = WebSession("test_A"), WebSession("test_B")
    a.toggle_tool("read_file", False)
    a.toggle_skill("probe", False)
    assert a.tool_registry is not b.tool_registry
    assert a.tool_registry._native_tools is owner._native_tools
    assert a.tool_registry._mcp_providers is owner._mcp_providers
    assert b.disabled_tools == owner.disabled_tools == {"write_file"}
    assert b.disabled_skills == owner.disabled_skills == {"disabled-default"}
    assert "isolation_probe" not in b.tool_registry.unlocked_tools
    assert b.tool_registry.drain_unlock_events() == []


def test_session_model_and_nested_config_are_independent(isolated_runtime):
    _, _, defaults = isolated_runtime
    before = deepcopy(defaults)
    a, b = WebSession("test_A"), WebSession("test_B")
    agent_mock = SimpleNamespace(citrine_model="default-model", stream_handler=SimpleNamespace(citrine_model="default-model"))
    a.agent = cast(Any, agent_mock)
    a.set_model("model-a")  # Infer provider from this session's configuration.
    a.llm.config["backends"]["openai"]["models"].append("private-model")
    assert a.llm.backend == "openai"
    assert agent_mock.citrine_model == agent_mock.stream_handler.citrine_model == "model-a"
    assert a.llm.full_config["llm"] is a.llm.config
    assert defaults == before
    assert b.llm.config == before["llm"]
    assert b.llm.backend == "ollama"
    assert WebSession("test_C").llm.config == before["llm"]


@pytest.mark.asyncio
async def test_interleaved_submissions_unlock_toggle_model_stdout_and_approvals(isolated_runtime):
    owner, executor, defaults = isolated_runtime
    a, b = WebSession("test_A"), WebSession("test_B")
    queues = {s.session_id: s.bridge.subscribe() for s in (a, b)}
    loaded, inspected = asyncio.Event(), asyncio.Event()
    ready = {s.session_id: asyncio.Event() for s in (a, b)}
    observations = {}

    async def turn_a(**kwargs):
        observations["a_context"] = await asyncio.to_thread(lambda: (get_registry(), executor.session_id))
        observations["loaded"] = await call_tool("load_skill", {"name": "probe"})
        a.toggle_tool("read_file", False)
        a.toggle_skill("probe", False)
        a.set_model("model-a", "openai")
        loaded.set()
        await inspected.wait()
        observations["a_unlocks"] = a.tool_registry.drain_unlock_events()
        observations["a_probe"] = await call_tool("isolation_probe", {})
        await approval(a)

    async def turn_b(**kwargs):
        await loaded.wait()
        observations["b_context"] = await asyncio.to_thread(lambda: (get_registry(), executor.session_id))
        observations["b_state"] = (
            set(b.tool_registry.unlocked_tools), set(b.tool_registry.disabled_tools),
            set(b.tool_registry.disabled_skills), b.llm.config["citrine_model"],
        )
        observations["b_probe"] = await call_tool("isolation_probe", {})
        b.tool_registry.clear_discovered_tools()
        inspected.set()
        await approval(b)

    async def approval(sess):
        # Identical call IDs must still have independent stdout and decisions.
        sess.bridge.create_streaming_terminal("same-id", "isolation_probe", sess.session_id)
        await asyncio.to_thread(sess.bridge.stream_to_terminal, "same-id", sess.session_id)
        sess.bridge.request_tool_approval("same-id", "isolation_probe", sess.session_id, {})
        ready[sess.session_id].set()
        observations[sess.session_id + "_decision"] = await sess.bridge.wait_for_approval("same-id")

    a.agent = cast(Any, SimpleNamespace(execute_turn=turn_a))
    b.agent = cast(Any, SimpleNamespace(execute_turn=turn_b))
    tasks = [asyncio.create_task(s.submit_message("isolate")) for s in (a, b)]
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in ready.values())), 3)
        a.bridge.resolve_approval("same-id", "approve")
        await tasks[0]
        assert not tasks[1].done()
        b.bridge.resolve_approval("same-id", "reject")
        await tasks[1]
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # Assert after both turns so a failure cannot prevent the interleaving.
    for sess in (a, b):
        events = []
        while not queues[sess.session_id].empty():
            events.append(queues[sess.session_id].get_nowait())
        assert not any(e["type"] == "error" for e in events)
        assert [e["text"] for e in events if e["type"] == "tool_stdout"] == [sess.session_id]
        assert [e["target"] for e in events if e["type"] == "approval_request"] == [sess.session_id]
        assert not sess.bridge._pending_approvals
    assert observations["test_A_decision"] == "approve"
    assert observations["test_B_decision"] == "reject"
    assert observations["a_context"] == (a.tool_registry, "test_A")
    assert observations["b_context"] == (b.tool_registry, "test_B")
    assert "SYSTEM SUCCESS" in observations["loaded"]
    unlocked, disabled, skills, model = observations["b_state"]
    assert "isolation_probe" not in unlocked
    assert "read_file" not in disabled
    assert "probe" not in skills
    assert model == "default-model"
    assert "not yet available" in observations["b_probe"]
    assert observations["a_unlocks"] == ["isolation_probe"]
    assert observations["a_probe"] == "test_A"
    assert owner.disabled_tools == owner.disabled_skills == set()
    assert defaults["llm"]["citrine_model"] == "default-model"
    assert executor.session_id is None
    assert get_registry() is owner


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
async def test_submit_scope_covers_setup_finalization_and_restores_on_failure(isolated_runtime, monkeypatch, failure):
    owner, executor, _ = isolated_runtime
    sess = WebSession("test_scope")
    seen = []

    def capture(*args):
        seen.append((get_registry(), executor.session_id))

    async def turn(**kwargs):
        await asyncio.to_thread(capture)
        raise failure("stop")

    sess.agent = cast(Any, SimpleNamespace(execute_turn=turn))
    monkeypatch.setattr(session_module.checkpoint_mgr, "create_checkpoint", capture)
    monkeypatch.setattr(sess, "persist_presentation", capture)
    with registry_module.registry_scope(owner), session_scope("outer"):
        if failure is asyncio.CancelledError:
            with pytest.raises(asyncio.CancelledError):
                await sess.submit_message("fail")
        else:
            await sess.submit_message("fail")
        assert get_registry() is owner
        assert getattr(executor, "session_id") == "outer"
    assert seen == [(sess.tool_registry, sess.session_id)] * 3
    assert getattr(executor, "session_id") is None


@pytest.mark.asyncio
async def test_initialize_preserves_fork_and_does_not_bind_shared_executor(isolated_runtime, monkeypatch, tmp_path):
    owner, executor, _ = isolated_runtime
    monkeypatch.setattr("src.core.workspace.WorkspaceManager", Mock())
    scribe = SimpleNamespace(
        initialize=AsyncMock(), session_dir=tmp_path / "session", turns_dir=tmp_path / "turns",
    )
    monkeypatch.setattr(session_module, "MemoryScribe", Mock(return_value=scribe))
    mock_react_agent = Mock()
    monkeypatch.setattr(session_module, "ReActAgent", mock_react_agent)
    monkeypatch.setattr("src.web.session_store.load_presentation_snapshot", lambda *args: None)
    monkeypatch.setattr(owner, "initialize", AsyncMock())
    sess = WebSession("test_init")
    fork = sess.tool_registry
    sess.toggle_tool("read_file", False)
    await sess.initialize()
    assert sess.tool_registry is fork and fork is not owner
    assert "read_file" in fork.disabled_tools
    assert executor.session_id is None
    assert executor._scribe is None
    owner.initialize.assert_not_awaited()
    assert mock_react_agent.call_args.kwargs["tool_registry"] is fork


@pytest.mark.asyncio
async def test_server_lifespan_initializes_policy_and_providers_before_forks(isolated_runtime, monkeypatch):
    from src.core.workspace_manifest import ToolPolicy
    from src.web import server, state

    owner, _, _ = isolated_runtime
    monkeypatch.setattr(state, "SERVER_CLOSING", False)
    monkeypatch.setattr(state, "DELETION_TASKS", {})
    monkeypatch.setattr(server, "ACTIVE_SESSIONS", {})
    monkeypatch.setattr(server.threading, "Thread", Mock())
    monkeypatch.setattr("src.core.workspace_manifest.load", lambda root: SimpleNamespace(
        tool_policy=ToolPolicy(mode="deny", names={"read_file"}), mcp_servers=[],
    ))
    provider = SimpleNamespace(initialize=AsyncMock(), shutdown=AsyncMock())
    owner.register_mcp_provider(provider)
    async with server.lifespan(server.app):
        provider.initialize.assert_awaited_once()
        a, b = WebSession("test_owner_A"), WebSession("test_owner_B")
        assert "read_file" not in a.tool_registry._base_unlocked
        assert "read_file" not in b.tool_registry._base_unlocked
        assert a.tool_registry._mcp_providers is b.tool_registry._mcp_providers is owner._mcp_providers
        await a.shutdown()
        await b.shutdown()
        provider.shutdown.assert_not_awaited()
    provider.shutdown.assert_awaited_once()
