# Citrine v0.3.0
# tests/web/test_server_hitl.py
# Purpose: Verify WebSocket delivery of approval_request and resolution via approval_response.

import pytest
import asyncio
from starlette.testclient import TestClient
from web.server import app, ACTIVE_SESSIONS


@pytest.fixture
def client():
    return TestClient(app)


def test_websocket_approval_request_and_response(client: TestClient):
    with client.websocket_connect("/ws") as ws:
        init_msg = ws.receive_json()
        assert init_msg["type"] == "session_init"
        session_id = init_msg["session_id"]
        assert session_id in ACTIVE_SESSIONS

        session = ACTIVE_SESSIONS[session_id]

        # 1. Trigger request_tool_approval on session bridge
        session.bridge.request_tool_approval(
            "call_test_1", "run_bash_command", "git status", {"command": "git status"}
        )

        # 2. Client receives approval_request
        req_msg = ws.receive_json()
        assert req_msg["type"] == "approval_request"
        assert req_msg["tool_call_id"] == "call_test_1"
        assert req_msg["name"] == "run_bash_command"
        assert req_msg["target"] == "git status"
        assert req_msg["arguments"] == {"command": "git status"}

        # 3. Client sends approval_response
        ws.send_json({
            "type": "approval_response",
            "tool_call_id": "call_test_1",
            "decision": "approve",
        })

        # Wait briefly for server to process message
        import time
        for _ in range(50):
            if session.bridge._approval_decisions.get("call_test_1") == "approve":
                break
            time.sleep(0.01)

        assert session.bridge._approval_decisions.get("call_test_1") == "approve"


def test_websocket_approval_response_reject(client: TestClient):
    with client.websocket_connect("/ws") as ws:
        init_msg = ws.receive_json()
        session_id = init_msg["session_id"]
        session = ACTIVE_SESSIONS[session_id]

        session.bridge.request_tool_approval(
            "call_test_2", "run_bash_command", "rm -rf /", {"command": "rm -rf /"}
        )

        req_msg = ws.receive_json()
        assert req_msg["type"] == "approval_request"
        assert req_msg["tool_call_id"] == "call_test_2"

        ws.send_json({
            "type": "approval_response",
            "tool_call_id": "call_test_2",
            "decision": "reject",
        })

        import time
        for _ in range(50):
            if session.bridge._approval_decisions.get("call_test_2") == "reject":
                break
            time.sleep(0.01)

        assert session.bridge._approval_decisions.get("call_test_2") == "reject"
