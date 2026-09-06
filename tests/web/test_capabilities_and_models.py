# Citrine v0.3.0
# tests/web/test_capabilities_and_models.py
# Purpose: Verify model selection and interactive capability endpoints and logic.

import pytest
from starlette.testclient import TestClient

from web.server import app, ACTIVE_SESSIONS
from web.session import WebSession, get_pulled_models, get_system_info


@pytest.fixture
def client():
    return TestClient(app)


def test_get_system_info_excludes_final_answer():
    """Verify final_answer never appears in system tools list."""
    info = get_system_info()
    assert "tools" in info
    assert "final_answer" not in info["tools"]


@pytest.mark.asyncio
async def test_get_pulled_models():
    """Verify get_pulled_models returns a list of dictionaries with model metadata."""
    models = await get_pulled_models()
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
    assert isinstance(data["models"], list)


def test_api_models_select_endpoint(client):
    # Without model name
    res = client.post("/api/models/select", json={"model": ""})
    assert res.status_code == 400

    # With valid model name (no active session)
    res = client.post("/api/models/select", json={"model": "test-model:latest"})
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["model"] == "test-model:latest"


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
    session.set_model("custom_model:latest")
    assert session.agent.citrine_model == "custom_model:latest"
    assert session.kernel.config["citrine_model"] == "custom_model:latest"

    # Tool toggling
    session.toggle_tool("file_system_op", False)
    assert "file_system_op" in session.disabled_tools
    session.toggle_tool("file_system_op", True)
    assert "file_system_op" not in session.disabled_tools

    # Bulk tool toggle
    session.toggle_all_tools(False)
    assert "file_system_op" in session.disabled_tools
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
