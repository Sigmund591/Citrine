# Citrine v0.3.0
# tests/web/test_capabilities_and_models.py
# Purpose: Verify model selection and interactive capability endpoints and logic.

from pathlib import Path

import pytest
from starlette.testclient import TestClient

import web.system_telemetry as telemetry
from web.server import app
from web.session import WebSession


@pytest.fixture
def client():
    return TestClient(app)


def test_system_telemetry_direct_imports_and_reexports():
    """Verify system telemetry functions can be imported directly and are re-exported by web.session."""
    import web.session as session_module
    import web.system_telemetry as telemetry_module

    assert session_module.get_memory_metrics is telemetry_module.get_memory_metrics
    assert session_module.get_pulled_models is telemetry_module.get_pulled_models
    assert session_module.get_system_info is telemetry_module.get_system_info

    # Direct call to system_telemetry module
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
    res = client.post("/api/models/select", json={"model": "test-model:latest", "backend": "openrouter"})
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["model"] == "test-model:latest"
    assert res.json()["backend"] == "openrouter"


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
    assert session.kernel.config["citrine_model"] == "custom_model:latest"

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


@pytest.mark.asyncio
async def test_skill_and_tool_persistence_across_sessions():
    from src.tools.tool_executor import registry
    from web.session import get_system_info

    # Clean starting slate
    session1 = WebSession()
    session1.toggle_all_tools(True)
    session1.toggle_all_skills(True)

    # Disable a tool and a skill in session1
    session1.toggle_tool("read_file", False)
    session1.toggle_skill("terminal-ops", False)

    # Verify global registry was updated
    assert "read_file" in registry.disabled_tools
    assert "terminal-ops" in registry.disabled_skills

    # get_system_info must reflect both disabled states
    info = get_system_info()
    assert "read_file" in info["disabled_tools"]
    assert "terminal-ops" in info["disabled_skills"]

    # Create a new session (simulating page reload / new websocket)
    session2 = WebSession()
    assert "read_file" in session2.disabled_tools
    assert "terminal-ops" in session2.disabled_skills

    # Clean up
    session2.toggle_all_tools(True)
    session2.toggle_all_skills(True)
    assert len(registry.disabled_tools) == 0
    assert len(registry.disabled_skills) == 0

