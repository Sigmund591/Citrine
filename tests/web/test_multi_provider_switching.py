# Citrine v0.5.0
# tests/web/test_multi_provider_switching.py
# Purpose: Simulate multi-turn conversations where the user switches models and backends
#          between turns, verifying LiteLLM kwargs, conversation history, and backend routing.

import json
import uuid
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from src.web.server import ACTIVE_SESSIONS, app
from src.web.session import WebSession


class MockDelta:
    def __init__(self, content=None, tool_calls=None, reasoning_content=None):
        self.content = content
        self.tool_calls = tool_calls
        self.reasoning_content = reasoning_content
        self.thinking = None
        self.reasoning = None


class MockChoice:
    def __init__(self, delta):
        self.delta = delta


class MockChunk:
    def __init__(self, choices=None, usage=None):
        self.choices = choices or []
        self.usage = usage


class MockFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class MockToolCall:
    def __init__(self, idx, id, name, arguments):
        self.index = idx
        self.id = id
        self.function = MockFunction(name, arguments)


@pytest.fixture
def mock_config():
    return {
        "kernel": {
            "active_backend": "ollama",
            "citrine_model": "ornith_1.5_9b_citrine:latest",
            "context_window": 65536,
            "max_output_tokens": 4096,
            "timeout_seconds": 60,
            "chat_temperature": 0.5,
            "enable_model_thinking": True,
            "backends": {
                "ollama": {
                    "base_url": "http://127.0.0.1:11434",
                    "num_keep": 8192,
                    "models": ["ornith_1.5_9b_citrine:latest", "qwen3.5_9b_citrine:latest"],
                },
                "openrouter": {
                    "models": ["anthropic/claude-3.7-sonnet", "deepseek/deepseek-r1"],
                },
                "gemini": {
                    "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
                },
                "openai": {
                    "base_url": "https://api.openai.com/v1",
                    "models": ["gpt-4o"],
                },
            },
        },
        "agent": {
            "turn_tool_budget": 10,
            "turn_max_iterations": 5,
            "max_thinking_chars": 4000,
            "max_tool_result_chars": 8000,
            "stream_flush_ms": 10,
            "stream_telemetry_interval": 1,
            "payload_token_threshold": 2000,
            "gap_annotation_threshold_seconds": 0,
            "timezone": "local",
        },
        "workspace": {
            "ignore_dirs": [".git"],
        },
    }


def _make_mock_stream_response(answer_text: str):
    """Create a mock LiteLLM stream yielding thinking + final_answer tool call."""
    async def mock_generator():
        # 1. Thinking delta
        yield MockChunk(choices=[MockChoice(MockDelta(reasoning_content="Let me think about this question..."))])

        # 2. final_answer tool call delta
        tc = MockToolCall(0, "call_final_123", "final_answer", json.dumps({"response": answer_text}))
        yield MockChunk(choices=[MockChoice(MockDelta(tool_calls=[tc]))])

        # 3. Usage chunk
        yield MockChunk(usage=MagicMock(completion_tokens=42))

    return mock_generator()


@pytest.mark.asyncio
async def test_multi_turn_provider_switching_simulation(mock_config):
    """Simulate a user having a multi-turn chat and switching models/providers between turns."""
    recorded_calls = []

    async def mock_acompletion(*args, **kwargs):
        recorded_calls.append(kwargs)
        turn_idx = len(recorded_calls)
        return _make_mock_stream_response(f"Response for turn {turn_idx}")

    sess_id = f"test_sim_{uuid.uuid4().hex[:8]}"

    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=mock_config), \
         patch("src.core.config.raw", return_value=mock_config), \
         patch("src.core.config._cache", mock_config), \
         patch("src.kernel.kernel_adapter.litellm.acompletion", new=mock_acompletion):

        session = WebSession(session_id=sess_id)
        await session.initialize()
        assert session.agent is not None

        # ── TURN 1: Default Ollama Model ──────────────────────────────────
        assert session.kernel.backend == "ollama"
        assert session.agent.citrine_model == "ornith_1.5_9b_citrine:latest"

        await session.submit_message("User turn 1: What is quantum physics?")

        assert len(recorded_calls) == 1
        call_1 = recorded_calls[0]
        assert call_1["model"] == "ollama_chat/ornith_1.5_9b_citrine:latest"
        assert call_1["api_base"] == "http://127.0.0.1:11434"
        assert call_1["think"] is True
        assert call_1["num_keep"] == 8192

        # Verify chat history recorded Turn 1
        assert len(session.session_log.events) >= 2
        assert session.session_log.events[0].content == "User turn 1: What is quantum physics?"

        # ── USER SWITCHES MODEL: OpenRouter Claude 3.7 ─────────────────────
        session.set_model("anthropic/claude-3.7-sonnet", backend="openrouter")
        assert session.kernel.backend == "openrouter"
        assert session.agent.citrine_model == "anthropic/claude-3.7-sonnet"
        assert session.agent.stream_handler.citrine_model == "anthropic/claude-3.7-sonnet"

        # ── TURN 2: OpenRouter Model Turn ─────────────────────────────────
        await session.submit_message("User turn 2: Summarize that in one sentence.")

        assert len(recorded_calls) == 2
        call_2 = recorded_calls[1]
        assert call_2["model"] == "openrouter/anthropic/claude-3.7-sonnet"
        assert "api_base" not in call_2
        assert call_2.get("include_reasoning") is True

        # Verify context carries forward from Turn 1 to Turn 2
        messages_t2 = call_2["messages"]
        user_msgs = [m["content"] for m in messages_t2 if m.get("role") == "user"]
        assert any("What is quantum physics?" in u for u in user_msgs)
        assert any("Summarize that in one sentence." in u for u in user_msgs)

        # ── USER SWITCHES MODEL: Gemini 2.5 Pro (Auto-detected backend) ──
        session.set_model("gemini-2.5-pro")
        assert session.kernel.backend == "gemini"
        assert session.agent.citrine_model == "gemini-2.5-pro"

        # ── TURN 3: Gemini Model Turn ─────────────────────────────────────
        await session.submit_message("User turn 3: Now translate to French.")

        assert len(recorded_calls) == 3
        call_3 = recorded_calls[2]
        assert call_3["model"] == "gemini/gemini-2.5-pro"
        assert "api_base" not in call_3

        # ── USER SWITCHES MODEL: Back to Ollama Qwen ─────────────────────
        session.set_model("qwen3.5_9b_citrine:latest")
        assert session.kernel.backend == "ollama"
        assert session.agent.citrine_model == "qwen3.5_9b_citrine:latest"

        # ── TURN 4: Ollama Model Turn ─────────────────────────────────────
        await session.submit_message("User turn 4: Thanks!")

        assert len(recorded_calls) == 4
        call_4 = recorded_calls[3]
        assert call_4["model"] == "ollama_chat/qwen3.5_9b_citrine:latest"
        assert call_4["api_base"] == "http://127.0.0.1:11434"
        assert call_4["think"] is True


def test_rest_api_and_websocket_model_switching(mock_config):
    """Test switching models via the REST endpoint and WebSocket handler."""
    client = TestClient(app)

    with patch("src.kernel.kernel_adapter.citrine_config.raw", return_value=mock_config), \
         patch("src.core.config.raw", return_value=mock_config), \
         patch("src.core.config._cache", mock_config), \
         patch("src.web.server.citrine_config.raw", return_value=mock_config), \
         patch("src.web.server.citrine_config._cache", mock_config), \
         patch("src.web.session.citrine_config.raw", return_value=mock_config), \
         patch("src.web.session.citrine_config._cache", mock_config):

        # 1. Test /api/models returns backends
        res = client.get("/api/models")
        assert res.status_code == 200
        data = res.json()
        assert "models" in data
        assert "active_backend" in data
        models = data["models"]
        # Models should have backend tags
        backends_found = {m.get("backend") for m in models if m.get("backend")}
        assert "openrouter" in backends_found
        assert "gemini" in backends_found
        assert "openai" in backends_found
        assert "ollama" in backends_found

        # 2. Test WebSocket connection and select_model message
        with client.websocket_connect("/ws") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "session_init"
            sess_id = init_msg["session_id"]
            session = ACTIVE_SESSIONS[sess_id]
            assert session.agent is not None

            # Send select_model for openrouter
            ws.send_json({
                "type": "select_model",
                "model": "anthropic/claude-3.7-sonnet",
                "backend": "openrouter",
            })
            resp = ws.receive_json()
            assert resp["type"] == "model_changed"
            assert resp["model"] == "anthropic/claude-3.7-sonnet"
            assert resp["backend"] == "openrouter"
            assert session.kernel.backend == "openrouter"
            assert session.agent.citrine_model == "anthropic/claude-3.7-sonnet"

            # Send select_model for gemini
            ws.send_json({
                "type": "select_model",
                "model": "gemini-2.5-pro",
                "backend": "gemini",
            })
            resp = ws.receive_json()
            assert resp["type"] == "model_changed"
            assert resp["model"] == "gemini-2.5-pro"
            assert resp["backend"] == "gemini"
            assert session.kernel.backend == "gemini"
            ws.close()

        # 3. Test REST POST /api/models/select
        res_select = client.post("/api/models/select", json={
            "model": "gpt-4o",
            "backend": "openai",
        })
        assert res_select.status_code == 200
        assert res_select.json()["status"] == "ok"
        assert res_select.json()["model"] == "gpt-4o"
        assert res_select.json()["backend"] == "openai"
