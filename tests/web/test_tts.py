# Citrine v0.6.1
# tests/web/test_tts.py
# Purpose: Verify on-demand TTS API endpoint and enable_tts=False behavior for web sessions.

import base64
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.web.server import app


@pytest.fixture
def client():
    return TestClient(app)


def test_api_tts_empty_text(client):
    """POST /api/tts with whitespace or empty text returns 400."""
    response = client.post("/api/tts", json={"text": "   "})
    assert response.status_code == 400
    assert "cannot be empty" in response.json()["detail"]


def test_api_tts_disabled(client):
    """POST /api/tts returns 503 when TTS engine is disabled."""
    with patch("src.audio.tts_engine.tts.enabled", False):
        response = client.post("/api/tts", json={"text": "Hello world"})
        assert response.status_code == 503
        assert "disabled" in response.json()["detail"]


def test_api_tts_synthesis_failed(client):
    """POST /api/tts returns 503 when synthesize_wav returns None."""
    with patch("src.audio.tts_engine.tts.enabled", True), \
         patch("src.audio.tts_engine.tts.synthesize_wav", return_value=None):
        response = client.post("/api/tts", json={"text": "Hello world"})
        assert response.status_code == 503
        assert "unavailable" in response.json()["detail"]


def test_api_tts_success(client):
    """POST /api/tts returns 200, audio/wav media type, and WAV bytes on success."""
    dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    with patch("src.audio.tts_engine.tts.enabled", True), \
         patch("src.audio.tts_engine.tts.synthesize_wav", return_value=dummy_wav):
        response = client.post("/api/tts", json={"text": "Hello world"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/wav"
        assert response.content == dummy_wav


def test_api_tts_stream_empty_text(client):
    """POST /api/tts/stream with whitespace or empty text returns 400."""
    response = client.post("/api/tts/stream", json={"text": "   "})
    assert response.status_code == 400
    assert "cannot be empty" in response.json()["detail"]


def test_api_tts_stream_disabled(client):
    """POST /api/tts/stream returns 503 when TTS engine is disabled."""
    with patch("src.audio.tts_engine.tts.enabled", False):
        response = client.post("/api/tts/stream", json={"text": "Hello world"})
        assert response.status_code == 503
        assert "disabled" in response.json()["detail"]


def test_api_tts_stream_success(client):
    """POST /api/tts/stream streams NDJSON lines conforming to TTSStreamChunk."""
    from src.audio.tts_engine import TTSChunkResult
    from src.web.schemas import TTSStreamChunk

    dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    chunks = [
        TTSChunkResult(sentence="First sentence.", wav_bytes=dummy_wav),
        TTSChunkResult(sentence="Second sentence.", wav_bytes=dummy_wav),
    ]
    with patch("src.audio.tts_engine.tts.enabled", True), \
         patch("src.audio.tts_engine.tts.iter_synthesize_wav", return_value=chunks):
        response = client.post("/api/tts/stream", json={"text": "First sentence. Second sentence."})
        assert response.status_code == 200
        assert "application/x-ndjson" in response.headers["content-type"]

        lines = [line for line in response.text.strip().split("\n") if line.strip()]
        assert len(lines) == 2

        chunk0 = TTSStreamChunk.model_validate_json(lines[0])
        assert chunk0.idx == 0
        assert chunk0.text == "First sentence."
        assert base64.b64decode(chunk0.audio) == dummy_wav

        chunk1 = TTSStreamChunk.model_validate_json(lines[1])
        assert chunk1.idx == 1
        assert chunk1.text == "Second sentence."
        assert base64.b64decode(chunk1.audio) == dummy_wav


def test_api_tts_stream_cached_success(client):
    """POST /api/tts/stream returns cached chunk 0 conforming to TTSStreamChunk."""
    from src.audio.tts_engine import _tts_cache_key, _tts_cache_put
    from src.web.schemas import TTSStreamChunk

    dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    test_phrase = "Cached audio response."
    cache_key = _tts_cache_key(test_phrase)
    _tts_cache_put(cache_key, dummy_wav)

    with patch("src.audio.tts_engine.tts.enabled", True):
        response = client.post("/api/tts/stream", json={"text": test_phrase})
        assert response.status_code == 200
        assert "application/x-ndjson" in response.headers["content-type"]

        lines = [line for line in response.text.strip().split("\n") if line.strip()]
        assert len(lines) == 1
        chunk = TTSStreamChunk.model_validate_json(lines[0])
        assert chunk.idx == 0
        assert chunk.text == test_phrase
        assert base64.b64decode(chunk.audio) == dummy_wav


def test_tts_stream_chunk_schema():
    """Verify TTSStreamChunk model validation and serialization contracts."""
    from src.web.schemas import TTSStreamChunk

    chunk = TTSStreamChunk(idx=42, text="Sample utterance", audio="YmFzZTY0")
    assert chunk.idx == 42
    assert chunk.text == "Sample utterance"
    assert chunk.audio == "YmFzZTY0"

    raw_json = chunk.model_dump_json()
    parsed = TTSStreamChunk.model_validate_json(raw_json)
    assert parsed == chunk



def test_react_agent_enable_tts_false():
    """ReActAgent with enable_tts=False does not configure stream TTS and never speaks."""
    llm = MagicMock()
    llm.config = {"citrine_model": "test-model"}
    ui = MagicMock()
    scribe = MagicMock()

    agent = ReActAgent(
        llm=llm,
        ui=ui,
        scribe=scribe,
        tool_registry=MagicMock(),
        enable_tts=False,
    )

    assert agent.enable_tts is False
    assert agent.stream_handler.on_tts_speak is None

    with patch("src.audio.tts_engine.tts.speak_raw") as mock_speak_raw:
        # Direct _speak call should be a no-op
        agent._speak("Test response")
        mock_speak_raw.assert_not_called()

        # _handle_final_answer should present to UI but not speak
        session_log = SessionLog()
        agent._handle_final_answer(
            arguments_raw='{"content": "Final response text"}',
            session_log=session_log,
            timestamp="2026-09-05T22:00:00",
            current_turn=1,
        )
        ui.present_turn_response.assert_called_once()
        mock_speak_raw.assert_not_called()


@pytest.mark.asyncio
async def test_web_session_initializes_agent_with_tts_false(tmp_path):
    """WebSession must initialize ReActAgent with enable_tts=False."""
    from src.web.session import WebSession

    sess = WebSession(session_id="20260905_120000")
    sess.llm = MagicMock()
    sess.llm.config = {"citrine_model": "test-model"}
    sess.bridge = MagicMock()
    sess.scribe = MagicMock()
    sess.scribe.turns_dir = tmp_path
    sess.tool_registry = MagicMock()
    sess.tool_executor = MagicMock()

    with patch("src.core.workspace.WorkspaceManager") as mock_mgr_cls:
        mock_mgr = mock_mgr_cls.return_value
        mock_mgr.ensure_critical_system_files = MagicMock()
        mock_mgr.generate_local_index = MagicMock()
        mock_mgr.update_master_index = MagicMock()

        await sess.initialize()

        assert sess.agent is not None
        assert sess.agent.enable_tts is False
