# Citrine
# tests/web/test_capabilities_and_models.py
# Purpose: Verify model selection and interactive capability endpoints and logic.

from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

import src.core.probes as telemetry
from src.core import config
from src.tools.registry import registry
from src.web import api_router, state
from src.web.server import app
from src.web.session import WebSession


@pytest.fixture(autouse=True)
def isolated_defaults(monkeypatch):
    monkeypatch.setattr(config, "_cache", deepcopy(config.raw()))
    monkeypatch.setattr(registry, "disabled_tools", set())
    monkeypatch.setattr(registry, "disabled_skills", set())
    monkeypatch.setattr(registry, "unlocked_tools", set(registry._base_unlocked))
    monkeypatch.setattr(registry, "_unlock_events", [])
    monkeypatch.setattr(state, "ACTIVE_SESSIONS", {})
    monkeypatch.setattr(api_router, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(state, "SERVER_CLOSING", False)
    monkeypatch.setattr(state, "DELETED_SESSION_IDS", set())
    monkeypatch.setattr(api_router, "get_pulled_models", AsyncMock(return_value=[]))


@pytest.fixture
def client():
    return TestClient(app)


def test_system_telemetry_direct_imports():
    """Verify system telemetry functions can be imported and executed directly."""
    import src.core.probes as telemetry_module

    # Direct call to probes module
    info = telemetry_module.get_system_info()
    assert "tools" in info
    assert "final_answer" not in info["tools"]

    # Direct call to memory metrics
    metrics = telemetry_module.get_memory_metrics(Path.cwd())
    assert isinstance(metrics, dict)
    assert "index_lines" in metrics
    assert "user_lines" in metrics
    assert "docs_count" in metrics


def test_get_system_info_excludes_final_answer():
    """Verify final_answer never appears in system tools list."""
    info = telemetry.get_system_info()
    assert "tools" in info
    assert "final_answer" not in info["tools"]


@pytest.mark.asyncio
async def test_get_pulled_models():
    """Verify get_pulled_models returns a list of dictionaries with model metadata."""
    models = await telemetry.get_pulled_models()
    assert isinstance(models, list)
    for m in models:
        assert "name" in m
        assert "size" in m
        assert "family" in m


def test_api_models_endpoint(client):
    res = client.get("/api/models")
    assert res.status_code == 200
    data = res.json()
    assert "models" in data
    assert "current_model" in data
    assert "active_backend" in data
    assert isinstance(data["models"], list)


def test_api_models_select_endpoint(client):
    # Without model name
    res = client.post("/api/models/select", json={"model": ""})
    assert res.status_code == 400

    # With valid model name and backend (no active session)
    res = client.post(
        "/api/models/select",
        json={"model": "test-model:latest", "backend": "openrouter", "reasoning_effort": "high"},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["model"] == "test-model:latest"
    assert res.json()["backend"] == "openrouter"
    assert res.json()["reasoning_effort"] == "high"


def test_api_models_refresh_endpoint(client, monkeypatch):
    monkeypatch.setattr(api_router, "get_pulled_models", AsyncMock(return_value=[{"name": "test"}]))
    res = client.post("/api/models/refresh")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["count"] == 1


def test_api_system_capabilities_endpoint(client):
    res = client.get("/api/system/capabilities")
    assert res.status_code == 200
    data = res.json()
    assert "tools" in data
    assert "skills" in data
    assert "disabled_tools" in data
    assert "disabled_skills" in data
    assert "final_answer" not in data["tools"]


def test_api_capabilities_toggle_endpoint(client):
    # Toggle tool
    res = client.post(
        "/api/system/capabilities/toggle",
        json={"kind": "tool", "name": "bash", "enabled": False},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    # Re-enable tool
    res = client.post(
        "/api/system/capabilities/toggle",
        json={"kind": "tool", "name": "bash", "enabled": True},
    )
    assert res.status_code == 200

    # Toggle skill
    res = client.post(
        "/api/system/capabilities/toggle",
        json={"kind": "skill", "name": "terminal-ops", "enabled": False},
    )
    assert res.status_code == 200

    # Invalid kind
    res = client.post(
        "/api/system/capabilities/toggle",
        json={"kind": "unknown", "name": "foo", "enabled": True},
    )
    assert res.status_code == 400


def test_api_capabilities_toggle_all_endpoint(client):
    # Disable all tools
    res = client.post(
        "/api/system/capabilities/toggle-all",
        json={"kind": "tool", "enabled": False},
    )
    assert res.status_code == 200

    # Enable all tools
    res = client.post(
        "/api/system/capabilities/toggle-all",
        json={"kind": "tool", "enabled": True},
    )
    assert res.status_code == 200

    # Toggle all skills
    res = client.post(
        "/api/system/capabilities/toggle-all",
        json={"kind": "skill", "enabled": False},
    )
    assert res.status_code == 200

    res = client.post(
        "/api/system/capabilities/toggle-all",
        json={"kind": "skill", "enabled": True},
    )
    assert res.status_code == 200


@pytest.mark.asyncio
async def test_session_capability_and_model_methods():
    session = WebSession()
    await session.initialize()

    # Model setting
    assert session.agent is not None
    session.set_model("custom_model:latest")
    assert session.agent.citrine_model == "custom_model:latest"
    assert session.llm.config["citrine_model"] == "custom_model:latest"

    # Tool toggling
    session.toggle_tool("read_file", False)
    assert "read_file" in session.disabled_tools
    session.toggle_tool("read_file", True)
    assert "read_file" not in session.disabled_tools

    # Bulk tool toggle
    session.toggle_all_tools(False)
    assert "read_file" in session.disabled_tools
    assert "final_answer" not in session.disabled_tools
    session.toggle_all_tools(True)
    assert len(session.disabled_tools) == 0

    # Skill toggling
    session.toggle_skill("terminal-ops", False)
    assert "terminal-ops" in session.disabled_skills
    session.toggle_skill("terminal-ops", True)
    assert "terminal-ops" not in session.disabled_skills

    # Bulk skill toggle
    session.toggle_all_skills(False, ["skill-a", "skill-b"])
    assert "skill-a" in session.disabled_skills
    assert "skill-b" in session.disabled_skills
    session.toggle_all_skills(True)
    assert len(session.disabled_skills) == 0


def test_skill_and_tool_defaults_are_copied_not_shared_across_sessions():
    registry.disable_tool("write_file")
    registry.disable_skill("default-disabled")
    session1 = WebSession("test_capability_A")
    session1.toggle_tool("read_file", False)
    session1.toggle_skill("terminal-ops", False)

    assert registry.disabled_tools == {"write_file"}
    assert registry.disabled_skills == {"default-disabled"}
    info = telemetry.get_system_info()
    assert info["disabled_tools"] == ["write_file"]
    assert info["disabled_skills"] == ["default-disabled"]

    session2 = WebSession("test_capability_B")
    assert session2.disabled_tools == {"write_file"}
    assert session2.disabled_skills == {"default-disabled"}
    session2.toggle_all_tools(True)
    session2.toggle_all_skills(True)
    assert session1.disabled_tools == {"write_file", "read_file"}
    assert session1.disabled_skills == {"default-disabled", "terminal-ops"}
    assert registry.disabled_tools == {"write_file"}
    assert registry.disabled_skills == {"default-disabled"}


@pytest.fixture
def live_sessions():
    a, b = WebSession("test_rest_A"), WebSession("test_rest_B")
    state.ACTIVE_SESSIONS.update({a.session_id: a, b.session_id: b})
    return a, b


def test_rest_model_target_and_home_defaults_do_not_broadcast(client, live_sessions):
    a, b = live_sessions
    before = deepcopy(config.raw())
    b_config = deepcopy(b.llm.config)
    result = client.post("/api/models/select", json={
        "session_id": a.session_id, "model": "session-model", "backend": "openai",
    })
    assert result.status_code == 200
    assert a.llm.config["citrine_model"] == "session-model"
    assert a.llm.backend == "openai"
    assert b.llm.config == b_config
    assert config.raw() == before
    assert client.get("/api/models", params={"session_id": a.session_id}).json()["current_model"] == "session-model"

    assert client.post("/api/models/select", json={
        "model": "home-model", "backend": "ollama",
    }).status_code == 200
    # GET must not reload disk config and silently discard the Home selection.
    home = client.get("/api/models").json()
    assert home["current_model"] == "home-model"
    assert home["active_backend"] == "ollama"
    assert a.llm.config["citrine_model"] == "session-model"
    assert b.llm.config == b_config
    fresh = WebSession("test_rest_C")
    assert fresh.llm.config["citrine_model"] == "home-model"
    assert fresh.llm.backend == "ollama"


def test_rest_model_select_with_token_limits(client, live_sessions):
    a, _ = live_sessions
    res = client.post("/api/models/select", json={
        "session_id": a.session_id,
        "model": "claude-custom",
        "backend": "openrouter",
        "context_window": 131072,
        "max_output_tokens": 8192,
    })
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["model"] == "claude-custom"
    assert body["backend"] == "openrouter"
    assert body["context_window"] == 131072
    assert body["max_output_tokens"] == 8192
    assert a.llm.config["context_window"] == 131072
    assert a.llm.config["max_output_tokens"] == 8192


@pytest.mark.parametrize("kind,name", [("tool", "read_file"), ("skill", "terminal-ops")])
def test_rest_capability_target_and_home_defaults_do_not_broadcast(client, live_sessions, kind, name):
    a, b = live_sessions
    field = "disabled_tools" if kind == "tool" else "disabled_skills"
    endpoint = "/api/system/capabilities"
    assert client.post(endpoint + "/toggle", json={
        "session_id": a.session_id, "kind": kind, "name": name, "enabled": False,
    }).status_code == 200
    assert name in getattr(a, field)
    assert name not in getattr(b, field)
    assert name not in getattr(registry, field)
    assert name in client.get(endpoint, params={"session_id": a.session_id}).json()[field]
    assert name not in client.get(endpoint).json()[field]

    assert client.post(endpoint + "/toggle", json={
        "kind": kind, "name": name, "enabled": False,
    }).status_code == 200
    assert name in getattr(registry, field)
    assert name not in getattr(b, field)
    assert name in client.get(endpoint).json()[field]
    fresh = WebSession("test_rest_C")
    assert name in getattr(fresh, field)

    assert client.post(endpoint + "/toggle", json={
        "session_id": a.session_id, "kind": kind, "name": name, "enabled": True,
    }).status_code == 200
    assert name not in getattr(a, field)
    assert name in getattr(registry, field)
    assert name in getattr(fresh, field)


@pytest.mark.parametrize("kind", ["tools", "skills"])
def test_rest_bulk_capabilities_are_scoped(client, live_sessions, kind):
    a, b = live_sessions
    field = "disabled_" + kind
    payload = {"kind": kind, "enabled": False, "items": ["probe"]}
    endpoint = "/api/system/capabilities/toggle-all"
    assert client.post(endpoint, json={**payload, "session_id": a.session_id}).status_code == 200
    disabled = set(getattr(a, field))
    assert disabled
    assert "final_answer" not in disabled
    assert not getattr(b, field)
    assert not getattr(registry, field)
    assert client.post(endpoint, json=payload).status_code == 200
    assert getattr(registry, field) == disabled
    assert not getattr(b, field)
    assert client.post(endpoint, json={**payload, "enabled": True, "session_id": a.session_id}).status_code == 200
    assert not getattr(a, field)
    assert getattr(registry, field) == disabled
    fresh = WebSession("test_rest_C")
    assert getattr(fresh, field) == disabled
    assert client.post(endpoint, json={**payload, "enabled": True}).status_code == 200
    assert not getattr(registry, field)
    assert getattr(fresh, field) == disabled


@pytest.mark.parametrize("method,path,payload", [
    ("get", "/api/models", {}),
    ("get", "/api/system/capabilities", {}),
    ("post", "/api/models/select", {"model": "no-leak"}),
    ("post", "/api/system/capabilities/toggle", {"kind": "tool", "name": "read_file", "enabled": False}),
    ("post", "/api/system/capabilities/toggle-all", {"kind": "skills", "items": ["probe"], "enabled": False}),
])
@pytest.mark.parametrize("target,status", [("missing", 404), ("", 404), ("deleted", 409), ("closing", 409)])
def test_rest_explicit_unavailable_target_never_falls_back(client, live_sessions, method, path, payload, target, status):
    a, b = live_sessions
    before = deepcopy(config.raw())
    state.DELETED_SESSION_IDS.add("deleted")
    if target == "closing":
        a.begin_close()
        target = a.session_id
    if method == "get":
        result = client.get(path, params={"session_id": target})
    else:
        result = client.post(path, json={**payload, "session_id": target})
    assert result.status_code == status
    assert config.raw() == before
    assert not a.disabled_tools and not b.disabled_tools
    assert not a.disabled_skills and not b.disabled_skills
    assert not registry.disabled_tools and not registry.disabled_skills


def test_rest_websocket_defaults_target_and_close_lifecycle(client, monkeypatch):
    from src.web import ws_handler

    # Keep boot/persistence mocked; exercise the real constructor, socket
    # ownership, REST routing, toggles, and shutdown implementation.
    monkeypatch.setattr(ws_handler, "ACTIVE_SESSIONS", state.ACTIVE_SESSIONS)
    monkeypatch.setattr(WebSession, "initialize", AsyncMock())
    monkeypatch.setattr(WebSession, "persist_presentation", lambda self: None)
    path = "/api/system/capabilities"
    first_id = client.post("/api/sessions").json()["sessionId"]
    with client.websocket_connect("/ws", params={"session_id": first_id}) as first:
        assert first.receive_json()["type"] == "session_init"
        a = state.ACTIVE_SESSIONS[first_id]
        second_id = client.post("/api/sessions").json()["sessionId"]
        with client.websocket_connect("/ws", params={"session_id": second_id}) as second:
            assert second.receive_json()["type"] == "session_init"
            b = state.ACTIVE_SESSIONS[second_id]
            assert client.post(path + "/toggle", json={
                "kind": "tool", "name": "write_file", "enabled": False,
            }).status_code == 200
            assert registry.disabled_tools == {"write_file"}
            assert a.disabled_tools == b.disabled_tools == set()

            assert client.post(path + "/toggle", json={
                "session_id": first_id, "kind": "tool", "name": "read_file", "enabled": False,
            }).status_code == 200
            assert a.disabled_tools == {"read_file"}
            assert not b.disabled_tools
            assert registry.disabled_tools == {"write_file"}
            assert client.get(path, params={"session_id": first_id}).json()["disabled_tools"] == ["read_file"]
            assert client.get(path).json()["disabled_tools"] == ["write_file"]

            # DELETE awaits actual shutdown; the socket must receive its close fence.
            assert client.delete(f"/api/sessions/{first_id}").status_code == 200
            assert first.receive_json()["type"] == "session_closing"
            assert a.is_closing
            assert first_id not in state.ACTIVE_SESSIONS
            assert registry.disabled_tools == {"write_file"}
            assert not b.disabled_tools

        third_id = client.post("/api/sessions").json()["sessionId"]
        with client.websocket_connect("/ws", params={"session_id": third_id}) as third:
            assert third.receive_json()["type"] == "session_init"
            fresh = state.ACTIVE_SESSIONS[third_id]
            assert fresh.disabled_tools == {"write_file"}
            assert "read_file" not in fresh.disabled_tools
            assert client.get(path).json()["disabled_tools"] == ["write_file"]


def test_rest_capability_toggle_with_fanout(client, live_sessions):
    a, b = live_sessions
    endpoint = "/api/system/capabilities/toggle"

    # Toggle with fanout=True propagates to registry AND all ACTIVE_SESSIONS
    res = client.post(endpoint, json={
        "kind": "tool",
        "name": "bash",
        "enabled": False,
        "fanout": True,
    })
    assert res.status_code == 200
    assert "bash" in registry.disabled_tools
    assert "bash" in a.disabled_tools
    assert "bash" in b.disabled_tools

    # Re-enable with fanout=True
    res = client.post(endpoint, json={
        "kind": "tool",
        "name": "bash",
        "enabled": True,
        "fanout": True,
    })
    assert res.status_code == 200
    assert "bash" not in registry.disabled_tools
    assert "bash" not in a.disabled_tools
    assert "bash" not in b.disabled_tools


def test_rest_bulk_capabilities_with_fanout(client, live_sessions):
    a, b = live_sessions
    endpoint = "/api/system/capabilities/toggle-all"

    # Bulk disable tools with fanout=True
    res = client.post(endpoint, json={
        "kind": "tools",
        "enabled": False,
        "fanout": True,
    })
    assert res.status_code == 200
    assert registry.disabled_tools
    assert a.disabled_tools
    assert b.disabled_tools


@pytest.mark.asyncio
async def test_workspace_manager_lifespan_scoping(monkeypatch):
    """Verify that when state.WORKSPACE_INDEXED is True, session initialize skips re-indexing."""
    from unittest.mock import Mock

    mock_mgr = Mock()
    monkeypatch.setattr("src.core.workspace.WorkspaceManager", mock_mgr)
    monkeypatch.setattr(state, "WORKSPACE_INDEXED", True)

    sess = WebSession("test_lifespan_skip")
    await sess.initialize()
    # WorkspaceManager should NOT be called when already indexed
    assert mock_mgr.call_count == 0


@pytest.mark.asyncio
async def test_model_backend_deduction_limit_reset_and_pulled_models_preserves_home_selection(
    monkeypatch,
):
    """Verify ollama backend deduction, context limit reset on model switch, and get_pulled_models Home preservation."""
    from unittest.mock import patch

    # 1. Explicit ollama prefix or configured ollama model must deduce 'ollama' even when active_backend is 'openrouter'
    llm_root = config.raw().setdefault("llm", {})
    llm_root["active_backend"] = "openrouter"
    llm_root["backend"] = "openrouter"
    llm_root["backends"] = {"ollama": {"models": ["qwen3:8b"]}}

    assert config.get_active_backend(model="ollama/llama3:8b") == "ollama"
    assert config.get_active_backend(model="qwen3:8b") == "ollama"

    # 2. Switching models without explicit context_window/max_output_tokens must clear stale overrides
    sess_cfg: dict = {}
    config.apply_model_selection(
        sess_cfg,
        model="claude-large",
        backend="openrouter",
        context_window=200000,
        max_output_tokens=16384,
    )
    assert sess_cfg["context_window"] == 200000
    assert sess_cfg["max_output_tokens"] == 16384

    config.apply_model_selection(sess_cfg, model="qwen3:8b", backend="ollama")
    assert "context_window" not in sess_cfg
    assert "max_output_tokens" not in sess_cfg

    # 3. Real telemetry.get_pulled_models() must not reload disk config and wipe in-memory Home selection
    config.apply_model_selection(llm_root, model="home-picked:latest", backend="ollama")
    assert config.get_active_model() == "home-picked:latest"

    with (
        patch("httpx.AsyncClient.get", side_effect=OSError("offline")),
        patch("src.core.openrouter_models.fetch_openrouter_models", new=AsyncMock(return_value=[])),
    ):
        models = await telemetry.get_pulled_models()

    assert config.get_active_model() == "home-picked:latest"
    assert any(m["name"] == "home-picked:latest" for m in models)


