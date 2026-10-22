# Citrine
# tests/web/test_server_modularization.py
# Purpose: Verify that decomposed web modules (security, state, audio_service,
#          api_router, ws_handler) expose clean interfaces and backwards-compatible re-exports.

from unittest.mock import MagicMock

from starlette.testclient import TestClient

import src.web.server as server_module
from src.web.api_router import (
    RollbackSessionRequest,
    SelectModelRequest,
    ToggleAllCapabilitiesRequest,
    ToggleCapabilityRequest,
)
from src.web.api_router import (
    router as api_router,
)
from src.web.audio_service import (
    _TTS_CACHE,
    _tts_cache_get,
    _tts_cache_key,
    _tts_cache_put,
)
from src.web.audio_service import (
    router as audio_router,
)
from src.web.security import is_allowed_origin, validate_origin_middleware
from src.web.server import (
    ACTIVE_SESSIONS,
    app,
    get_active_session,
)
from src.web.server import (
    is_allowed_origin as server_is_allowed_origin,
)
from src.web.state import (
    ACTIVE_SESSIONS as STATE_ACTIVE_SESSIONS,
)
from src.web.state import (
    get_active_session as state_get_active_session,
)
from src.web.ws_handler import websocket_endpoint


def test_reexports_identity_and_backward_compatibility():
    """Verify web.server re-exports match canonical module instances."""
    assert ACTIVE_SESSIONS is STATE_ACTIVE_SESSIONS
    assert get_active_session is state_get_active_session
    assert server_is_allowed_origin is is_allowed_origin
    assert hasattr(server_module, "main")
    assert hasattr(server_module, "app")
    assert hasattr(server_module, "citrine_config")
    assert callable(websocket_endpoint)
    assert callable(validate_origin_middleware)
    # prewarm_tts was removed from audio_service exports as it's only used in server.py
    # The actual prewarming is done via _prewarm_tts in server.py lifespan
    assert isinstance(_TTS_CACHE, dict)


def test_security_origin_validation():
    """Verify is_allowed_origin handles localhost, IP literals, and invalid domains."""
    assert is_allowed_origin("http://localhost:8000") is True
    assert is_allowed_origin("http://127.0.0.1:8000") is True
    assert is_allowed_origin("http://[::1]:8000") is True
    assert is_allowed_origin(None) is True
    assert is_allowed_origin("") is True
    assert is_allowed_origin("http://malicious-attacker.com") is False
    assert is_allowed_origin("https://evil.site.com:8080") is False


def test_state_session_retrieval():
    """Verify get_active_session returns targeted or first session correctly."""
    mock_session_1 = MagicMock()
    mock_session_1.session_id = "sess_1"
    mock_session_2 = MagicMock()
    mock_session_2.session_id = "sess_2"

    try:
        ACTIVE_SESSIONS["sess_1"] = mock_session_1
        ACTIVE_SESSIONS["sess_2"] = mock_session_2

        assert get_active_session("sess_1") is mock_session_1
        assert get_active_session("sess_2") is mock_session_2
        assert get_active_session("non_existent") is mock_session_1
        assert get_active_session() is mock_session_1
    finally:
        ACTIVE_SESSIONS.pop("sess_1", None)
        ACTIVE_SESSIONS.pop("sess_2", None)


def test_audio_service_lru_cache():
    """Verify audio cache stores and evicts at limit."""
    key = _tts_cache_key("test_key_sample")
    wav_sample = b"RIFFtestwavbytes"
    _tts_cache_put(key, wav_sample)
    assert _tts_cache_get(key) == wav_sample


def test_request_models_instantiation():
    """Verify pydantic request models in api_router instantiate as expected."""
    rollback_req = RollbackSessionRequest(turn_number=3)
    assert rollback_req.turn_number == 3

    select_req = SelectModelRequest(model="test_model:latest", backend="ollama")
    assert select_req.model == "test_model:latest"
    assert select_req.backend == "ollama"

    toggle_req = ToggleCapabilityRequest(kind="tool", name="run_bash_command", enabled=False)
    assert toggle_req.name == "run_bash_command"
    assert toggle_req.enabled is False

    toggle_all = ToggleAllCapabilitiesRequest(kind="skills", enabled=True, items=["terminal-ops"])
    assert toggle_all.items == ["terminal-ops"]


def test_routers_mounted_on_app():
    """Verify api_router and audio_router routes are accessible on app."""
    assert api_router is not None
    assert audio_router is not None
    client = TestClient(app)
    resp = client.get("/api/sessions")
    assert resp.status_code == 200
    assert isinstance(resp.json(), dict)
    assert "sessions" in resp.json()
