"""Session capability isolation, nested dispatch, and shared provider ownership."""

import asyncio
from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock

import pytest

import src.tools.registry as registry_module
from src.tools.builtin.dispatch_ops import call_tool
from src.tools.builtin.skill_ops import load_skill
from src.tools.registry import ToolRegistry
from src.tools.workspace_context import get_executor, session_scope


@pytest.fixture
def owner(monkeypatch, workspace_context):
    registry = ToolRegistry()
    registry.tool("call_tool")(call_tool)
    registry.tool("load_skill")(load_skill)

    @registry.tool("isolated_probe")
    async def probe():
        return get_executor().session_id

    monkeypatch.setattr(registry_module, "registry", registry)
    monkeypatch.setattr(
        "src.tools.builtin.skill_ops._read_skills_manifest",
        lambda: [{"name": "probe", "path": "probe/SKILL.md"}],
    )
    monkeypatch.setattr("pathlib.Path.exists", lambda self: True)
    monkeypatch.setattr(
        "pathlib.Path.read_text",
        lambda self, **kwargs: "---\nallowed-tools: isolated_probe\n---\nProbe skill",
    )
    return registry


def fork(owner):
    # Before the fix, reproduce WebSession's shared-global registry assignment.
    return owner.fork_session() if hasattr(owner, "fork_session") else owner


def scope(registry):
    return registry_module.registry_scope(registry) if hasattr(registry_module, "registry_scope") else nullcontext()


@pytest.mark.asyncio
async def test_interleaved_unlock_toggle_and_nested_dispatch(owner):
    a, b = fork(owner), fork(owner)
    loaded = asyncio.Event()
    checked = asyncio.Event()

    async def session_a():
        with session_scope("A"), scope(a):
            result = await a.dispatch("call_tool", {
                "name": "load_skill", "arguments": {"name": "probe"},
            })
            assert "SYSTEM SUCCESS" in result
            a.disable_skill("probe")
            a.disable_tool("read_file")
            loaded.set()
            await checked.wait()
            assert a.drain_unlock_events() == ["isolated_probe"]
            assert await a.dispatch("call_tool", {
                "name": "isolated_probe", "arguments": {},
            }) == "A"

    async def session_b():
        with session_scope("B"), scope(b):
            await loaded.wait()
            try:
                assert "isolated_probe" not in b.unlocked_tools
                assert "read_file" not in b.disabled_tools
                assert "probe" not in b.disabled_skills
                assert b.drain_unlock_events() == []
                assert "not yet available" in await b.dispatch("call_tool", {
                    "name": "isolated_probe", "arguments": {},
                })
                assert "SYSTEM SUCCESS" in await b.dispatch("load_skill", {"name": "probe"})
                b.disable_tool("isolated_probe")
                assert "not yet available" in await b.dispatch("call_tool", {
                    "name": "isolated_probe", "arguments": {},
                })
                b.clear_discovered_tools()
                assert b.drain_unlock_events() == []
            finally:
                checked.set()

    await asyncio.wait_for(asyncio.gather(session_a(), session_b()), timeout=5)
    assert "isolated_probe" not in owner.unlocked_tools
    assert owner.disabled_tools == set()
    assert owner.disabled_skills == set()
    assert owner.drain_unlock_events() == []


@pytest.mark.asyncio
async def test_dispatch_binds_receiver_without_explicit_scope(owner):
    view = fork(owner)
    with session_scope("direct"):
        assert "SYSTEM SUCCESS" in await view.dispatch("load_skill", {"name": "probe"})
        assert view.drain_unlock_events() == ["isolated_probe"]
        assert owner.drain_unlock_events() == []
        assert await view.dispatch("call_tool", {
            "name": "isolated_probe", "arguments": {},
        }) == "direct"


@pytest.mark.asyncio
async def test_provider_lifecycle_is_owned_only_by_root(monkeypatch):
    monkeypatch.setattr("src.core.config.get", lambda *args: [])
    owner = ToolRegistry()
    provider = MagicMock()
    provider.initialize = AsyncMock()
    provider.shutdown = AsyncMock()
    owner.register_mcp_provider(provider)
    await owner.initialize()
    a, b = owner.fork_session(), owner.fork_session()
    await asyncio.gather(a.initialize(), b.initialize())
    await a.shutdown()
    provider.initialize.assert_awaited_once()
    provider.shutdown.assert_not_awaited()
    await owner.shutdown()
    provider.shutdown.assert_awaited_once()


@pytest.mark.asyncio
async def test_scope_restoration_threads_and_cancellation(owner):
    a, b = owner.fork_session(), owner.fork_session()
    fallback = registry_module.get_registry()
    with registry_module.registry_scope(a), session_scope("A"):
        assert await asyncio.to_thread(registry_module.get_registry) is a
        with pytest.raises(RuntimeError), registry_module.registry_scope(b):
            assert registry_module.get_registry() is b
            raise RuntimeError("abort nested scope")
        assert registry_module.get_registry() is a
        with pytest.raises(asyncio.CancelledError), registry_module.registry_scope(b):
            raise asyncio.CancelledError()
        assert registry_module.get_registry() is a
        assert get_executor().session_id == "A"
    assert registry_module.get_registry() is fallback


def test_fork_copies_capabilities_but_not_discoveries(owner):
    owner.disable_tool("read_file")
    owner.disable_skill("probe")
    owner.unlock_tool("isolated_probe")
    view = owner.fork_session()
    assert view.disabled_tools == {"read_file"}
    assert view.disabled_skills == {"probe"}
    assert "isolated_probe" not in view.unlocked_tools
    assert view.drain_unlock_events() == []
    assert view.list_tools()[0] is owner.list_tools()[0]
    view.enable_all_tools()
    view.enable_all_skills()
    assert owner.disabled_tools == {"read_file"}
    assert owner.disabled_skills == {"probe"}
    with pytest.raises(RuntimeError, match="root registry"):
        view.tool("new_tool")(lambda: "no")
    with pytest.raises(RuntimeError, match="owner"):
        view.register_mcp_provider(MagicMock())


def test_shared_schema_is_immutable_and_requests_are_independent(owner):
    from dataclasses import FrozenInstanceError

    view = owner.fork_session()
    definition = view.list_tools()[0]
    with pytest.raises(FrozenInstanceError):
        definition.description = "corrupted"
    with pytest.raises(TypeError):
        definition.parameters["properties"]["name"]["type"] = "integer"
    original = owner.get_litellm_tools()
    emitted = view.get_litellm_tools()
    emitted[0]["function"]["parameters"]["properties"].clear()
    assert owner.get_litellm_tools() == original
    view.disable_all_tools()
    view.disable_all_skills(["probe"])
    assert owner.get_litellm_tools() == original
    assert owner.disabled_skills == set()
    assert "final_answer" not in view.disabled_tools


@pytest.mark.asyncio
async def test_shared_provider_dispatch_obeys_session_toggle(owner):
    provider = MagicMock()
    provider.tool_names = {"remote"}

    async def execute(name, args):
        return str(registry_module.get_registry() is a)

    provider.execute = AsyncMock(side_effect=execute)
    owner.register_mcp_provider(provider)
    a, b = owner.fork_session(), owner.fork_session()
    a.unlock_tool("remote")
    b.unlock_tool("remote")
    b.disable_tool("remote")
    assert await a.dispatch("call_tool", {"name": "remote", "arguments": {}}) == "True"
    assert "not yet available" in await b.dispatch("call_tool", {
        "name": "remote", "arguments": {},
    })
    assert "disabled" in await b.dispatch("remote", {})
    provider.execute.assert_awaited_once()
