# Citrine
# tests/web/test_ws_schemas.py
# Purpose: Comprehensive unit and integration tests for Web WebSocket schemas,
#          discriminated unions, inbound validation, and error reporting.

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from src.web.api_router import (
    RollbackSessionRequest as RouterRollbackReq,
)
from src.web.api_router import (
    SelectModelRequest as RouterSelectReq,
)
from src.web.api_router import (
    ToggleAllCapabilitiesRequest as RouterToggleAllReq,
)
from src.web.api_router import (
    ToggleCapabilityRequest as RouterToggleReq,
)
from src.web.audio_service import TTSRequest as AudioTTSReq
from src.web.schemas import (
    RollbackSessionRequest,
    SelectModelRequest,
    ToggleAllCapabilitiesRequest,
    ToggleCapabilityRequest,
    TTSRequest,
    WSAbortMessage,
    WSApprovalRequestEvent,
    WSApprovalResolvedEvent,
    WSApprovalResponse,
    WSBlockEndEvent,
    WSBlockStartEvent,
    WSCapabilitiesUpdatedEvent,
    WSChunkEvent,
    WSClearTimelineEvent,
    WSCommandAction,
    WSErrorEvent,
    WSModelChangedEvent,
    WSNoticeEvent,
    WSRollbackTurnMessage,
    WSSelectModelMessage,
    WSSessionClosingEvent,
    WSSessionInitEvent,
    WSSetTurnEvent,
    WSStatusEvent,
    WSTelemetryEvent,
    WSToggleAllSkillsMessage,
    WSToggleAllToolsMessage,
    WSToggleSidebarEvent,
    WSToggleSkillMessage,
    WSToggleToolMessage,
    WSToolBudgetEvent,
    WSToolEndEvent,
    WSToolStartEvent,
    WSToolStdoutEvent,
    WSTurnCompleteEvent,
    WSTurnResponseEvent,
    WSTurnRollbackEvent,
    WSTurnStartEvent,
    WSUserMessage,
    WSUserMessageEvent,
    WSWorkGroupEndEvent,
    parse_client_message,
    parse_server_event,
)
from src.web.server import app


@pytest.fixture
def client():
    return TestClient(app)


# ── Inbound Client Message Parsing Tests ─────────────────────────────────────

class TestInboundClientMessages:
    """Test validation of incoming client WebSocket messages."""

    def test_parse_user_message(self):
        msg = parse_client_message({"type": "user_message", "content": "hello world"})
        assert isinstance(msg, WSUserMessage)
        assert msg.content == "hello world"

    def test_parse_command_action(self):
        msg = parse_client_message({"type": "command", "command": "/clear"})
        assert isinstance(msg, WSCommandAction)
        assert msg.command == "/clear"

    def test_parse_abort(self):
        msg = parse_client_message({"type": "abort"})
        assert isinstance(msg, WSAbortMessage)

    def test_parse_rollback_turn(self):
        msg = parse_client_message({"type": "rollback_turn", "turn_number": 3})
        assert isinstance(msg, WSRollbackTurnMessage)
        assert msg.turn_number == 3

    def test_parse_rollback_turn_defaults(self):
        msg = parse_client_message({"type": "rollback_turn"})
        assert isinstance(msg, WSRollbackTurnMessage)
        assert msg.turn_number == 1

    def test_parse_select_model(self):
        msg = parse_client_message({
            "type": "select_model",
            "model": "claude-3-7-sonnet",
            "backend": "openrouter",
            "context_window": 128000,
            "max_output_tokens": 8192,
        })
        assert isinstance(msg, WSSelectModelMessage)
        assert msg.model == "claude-3-7-sonnet"
        assert msg.backend == "openrouter"
        assert msg.context_window == 128000
        assert msg.max_output_tokens == 8192

    def test_parse_toggle_tool(self):
        msg = parse_client_message({
            "type": "toggle_tool",
            "name": "write_file",
            "enabled": False,
        })
        assert isinstance(msg, WSToggleToolMessage)
        assert msg.name == "write_file"
        assert msg.enabled is False

    def test_parse_toggle_all_tools(self):
        msg = parse_client_message({"type": "toggle_all_tools", "enabled": True})
        assert isinstance(msg, WSToggleAllToolsMessage)
        assert msg.enabled is True

    def test_parse_toggle_skill(self):
        msg = parse_client_message({
            "type": "toggle_skill",
            "name": "code-intelligence",
            "enabled": False,
        })
        assert isinstance(msg, WSToggleSkillMessage)
        assert msg.name == "code-intelligence"
        assert msg.enabled is False

    def test_parse_toggle_all_skills(self):
        msg = parse_client_message({
            "type": "toggle_all_skills",
            "enabled": False,
            "skills": ["skill_a", "skill_b"],
        })
        assert isinstance(msg, WSToggleAllSkillsMessage)
        assert msg.enabled is False
        assert msg.skills == ["skill_a", "skill_b"]

    def test_parse_approval_response_string(self):
        msg = parse_client_message({
            "type": "approval_response",
            "tool_call_id": "call_123",
            "decision": "approve",
        })
        assert isinstance(msg, WSApprovalResponse)
        assert msg.tool_call_id == "call_123"
        assert msg.decision == "approve"

    def test_parse_approval_response_with_modifications(self):
        msg = parse_client_message({
            "type": "approval_response",
            "tool_call_id": "call_456",
            "decision": "approve",
            "reason": "Safe path",
            "modified_args": {"command": "ls -l"},
        })
        assert isinstance(msg, WSApprovalResponse)
        assert msg.reason == "Safe path"
        assert msg.modified_args == {"command": "ls -l"}

    def test_parse_approval_response_structured_dict(self):
        msg = parse_client_message({
            "type": "approval_response",
            "tool_call_id": "call_789",
            "decision": {
                "approved": True,
                "reason": "OK",
                "modified_args": None,
            },
        })
        assert isinstance(msg, WSApprovalResponse)
        assert isinstance(msg.decision, dict)
        assert msg.decision["approved"] is True

    def test_reject_unknown_message_type(self):
        with pytest.raises(ValidationError):
            parse_client_message({"type": "unrecognized_action_xyz"})

    def test_reject_missing_type(self):
        with pytest.raises(ValidationError):
            parse_client_message({"content": "missing type"})

    def test_reject_invalid_field_types(self):
        with pytest.raises(ValidationError):
            parse_client_message({
                "type": "rollback_turn",
                "turn_number": "not_an_int",
            })

    def test_reject_non_dict_payload(self):
        with pytest.raises(ValidationError):
            parse_client_message("plain string instead of dict")


# ── Outbound Server Event Parsing Tests ───────────────────────────────────────

class TestOutboundServerEvents:
    """Test validation of outgoing server broadcast events."""

    def test_parse_session_init_event(self):
        evt = parse_server_event({
            "type": "session_init",
            "session_id": "sess_001",
            "model": "gemini-2.5-pro",
            "backend": "gemini",
            "context_window": 1048576,
            "max_output_tokens": 8192,
            "commands": [{"name": "/clear", "description": "clear"}],
            "tools": ["bash"],
            "skills": ["code-intelligence"],
            "disabled_tools": [],
            "disabled_skills": [],
            "is_busy": False,
            "turns": [],
            "status": {"state": "Idle"},
            "tool_budget": {"used": 0, "total": 15},
            "skill": "—",
        })
        assert isinstance(evt, WSSessionInitEvent)
        assert evt.session_id == "sess_001"
        assert evt.model == "gemini-2.5-pro"
        assert evt.backend == "gemini"
        assert evt.context_window == 1048576
        assert evt.max_output_tokens == 8192

    def test_parse_notice_event(self):
        evt = parse_server_event({
            "type": "notice",
            "text": "Operation finished",
            "level": "info",
            "seq": 42,
        })
        assert isinstance(evt, WSNoticeEvent)
        assert evt.text == "Operation finished"
        assert evt.seq == 42

    def test_parse_tool_events(self):
        start = parse_server_event({
            "type": "tool_start",
            "tool_call_id": "call_1",
            "name": "bash",
            "target": "ls",
            "seq": 1,
        })
        assert isinstance(start, WSToolStartEvent)

        stdout = parse_server_event({
            "type": "tool_stdout",
            "tool_call_id": "call_1",
            "text": "file.txt\n",
            "seq": 2,
        })
        assert isinstance(stdout, WSToolStdoutEvent)

        end = parse_server_event({
            "type": "tool_end",
            "name": "bash",
            "target": "ls",
            "status": "success",
            "tool_call_id": "call_1",
            "seq": 3,
        })
        assert isinstance(end, WSToolEndEvent)

    def test_parse_approval_events(self):
        req = parse_server_event({
            "type": "approval_request",
            "tool_call_id": "call_2",
            "name": "write_file",
            "target": "test.txt",
            "arguments": {"path": "test.txt"},
            "diff": "+line\n",
            "seq": 4,
        })
        assert isinstance(req, WSApprovalRequestEvent)

        res = parse_server_event({
            "type": "approval_resolved",
            "tool_call_id": "call_2",
            "decision": "approved",
            "seq": 5,
        })
        assert isinstance(res, WSApprovalResolvedEvent)

    def test_parse_lifecycle_and_ui_events(self):
        events = [
            ({"type": "clear_timeline", "seq": 1}, WSClearTimelineEvent),
            ({"type": "toggle_sidebar", "seq": 2}, WSToggleSidebarEvent),
            (
                {"type": "status", "state": "Working", "tps": 22.5, "seq": 3},
                WSStatusEvent,
            ),
            (
                {"type": "set_turn", "turn_id": "t1", "skill": "code", "seq": 4},
                WSSetTurnEvent,
            ),
            (
                {"type": "tool_budget", "used": 1, "total": 15, "seq": 5},
                WSToolBudgetEvent,
            ),
            ({"type": "turn_start", "turn_number": 1, "seq": 6}, WSTurnStartEvent),
            (
                {
                    "type": "turn_response",
                    "content": "Done",
                    "title": "Agent",
                    "next_steps": ["step1"],
                    "seq": 7,
                },
                WSTurnResponseEvent,
            ),
            ({"type": "turn_complete", "seq": 8}, WSTurnCompleteEvent),
            (
                {
                    "type": "turn_rollback",
                    "target_turn": 1,
                    "turns": [],
                    "reverted_files": ["a.txt"],
                    "seq": 9,
                },
                WSTurnRollbackEvent,
            ),
            (
                {"type": "user_message", "turn_number": 1, "content": "Hi", "seq": 10},
                WSUserMessageEvent,
            ),
            (
                {"type": "telemetry", "telemetry": {"tps": 18.0}, "seq": 11},
                WSTelemetryEvent,
            ),
            (
                {
                    "type": "block_start",
                    "title": "Thought",
                    "kind": "thinking",
                    "style": "accent",
                    "seq": 13,
                },
                WSBlockStartEvent,
            ),
            ({"type": "chunk", "text": "chunk...", "seq": 14}, WSChunkEvent),
            ({"type": "block_end", "seq": 15}, WSBlockEndEvent),
            ({"type": "work_group_end", "seq": 16}, WSWorkGroupEndEvent),
            (
                {
                    "type": "model_changed",
                    "model": "m",
                    "backend": "b",
                    "context_window": 65536,
                    "max_output_tokens": 4096,
                    "seq": 17,
                },
                WSModelChangedEvent,
            ),
            (
                {
                    "type": "capabilities_updated",
                    "disabled_tools": ["t1"],
                    "disabled_skills": [],
                    "seq": 18,
                },
                WSCapabilitiesUpdatedEvent,
            ),
            ({"type": "error", "text": "boom", "seq": 19}, WSErrorEvent),
            ({"type": "session_closing", "seq": 20}, WSSessionClosingEvent),
            (
                {
                    "type": "status",
                    "state": "Idle",
                    "tps": 0.0,
                    "memory": {"index_lines": 5, "user_lines": 1, "docs_count": 2},
                    "seq": 21,
                },
                WSStatusEvent,
            ),
        ]
        for data, expected_cls in events:
            parsed = parse_server_event(data)
            assert isinstance(parsed, expected_cls)
            if isinstance(parsed, WSStatusEvent) and data.get("memory") is not None:
                assert parsed.memory == data["memory"]


# ── REST Model Consistency Tests ──────────────────────────────────────────────

class TestRESTModelConsistency:
    """Test re-exported REST models between schemas and api_router/audio_service."""

    def test_reexported_models_identity(self):
        assert RollbackSessionRequest is RouterRollbackReq
        assert SelectModelRequest is RouterSelectReq
        assert ToggleCapabilityRequest is RouterToggleReq
        assert ToggleAllCapabilitiesRequest is RouterToggleAllReq
        assert TTSRequest is AudioTTSReq

    def test_instantiate_rest_requests(self):
        req1 = RollbackSessionRequest(turn_number=2)
        assert req1.turn_number == 2

        req2 = SelectModelRequest(
            model="test-model",
            backend="ollama",
            context_window=32768,
            max_output_tokens=2048,
        )
        assert req2.model == "test-model"
        assert req2.backend == "ollama"
        assert req2.context_window == 32768
        assert req2.max_output_tokens == 2048

        req3 = ToggleCapabilityRequest(kind="tool", name="bash", enabled=False)
        assert req3.name == "bash"
        assert req3.enabled is False

        req4 = ToggleAllCapabilitiesRequest(kind="tools", enabled=True, items=["bash"])
        assert req4.items == ["bash"]

        req5 = TTSRequest(text="Synthesize me")
        assert req5.text == "Synthesize me"


# ── Live WebSocket Protocol Inbound Validation Tests ─────────────────────────

def test_websocket_inbound_validation_error_recovery(client: TestClient):
    """Verify malformed frame returns an error frame without killing socket."""
    with client.websocket_connect("/ws") as ws:
        init_msg = ws.receive_json()
        assert init_msg["type"] == "session_init"
        assert "context_window" in init_msg
        assert "max_output_tokens" in init_msg

        # 1. Send invalid unknown message type
        ws.send_json({"type": "unsupported_unknown_foo"})
        err_msg = ws.receive_json()
        assert err_msg["type"] == "error"
        assert "Invalid message format" in err_msg["text"]

        # 2. Send invalid payload data types
        ws.send_json({"type": "rollback_turn", "turn_number": "not_an_int"})
        err_msg2 = ws.receive_json()
        assert err_msg2["type"] == "error"
        assert "Invalid message format" in err_msg2["text"]

        # 3. Connection is still healthy and accepts subsequent valid messages
        ws.send_json({
            "type": "toggle_tool",
            "name": "write_file",
            "enabled": False,
        })
        resp = ws.receive_json()
        assert resp["type"] == "capabilities_updated"
        assert "write_file" in resp["disabled_tools"]
