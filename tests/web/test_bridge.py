# Citrine
# tests/web/test_bridge.py
# Purpose: Verify that WebUIBridge translates every AgentUIBridge method
#          into the correct JSON event shape.

import asyncio

import pytest

from src.web.bridge import WebUIBridge


class SubscribedBridge(WebUIBridge):
    """Test-owned subscriber; production deliberately has no drain API."""

    def __init__(self):
        super().__init__()
        self.events = self.subscribe()
        self.last_seq = 0

    def checked_event(self, event):
        assert event["seq"] == self.last_seq + 1
        self.last_seq = event.pop("seq")
        return event

    def drain_nowait(self):
        if self.events.empty():
            return None
        return self.checked_event(self.events.get_nowait())

    async def drain(self):
        return self.checked_event(await self.events.get())


@pytest.fixture
def bridge():
    bridge = SubscribedBridge()
    yield bridge
    bridge.unsubscribe(bridge.events)


class TestNotifications:
    def test_info(self, bridge: SubscribedBridge):
        bridge.info("hello")
        event = bridge.drain_nowait()
        assert event == {"type": "notice", "text": "hello", "level": "info"}

    def test_warn(self, bridge: SubscribedBridge):
        bridge.warn("careful")
        event = bridge.drain_nowait()
        assert event == {"type": "notice", "text": "careful", "level": "warning"}

    def test_error(self, bridge: SubscribedBridge):
        bridge.error("oops")
        event = bridge.drain_nowait()
        assert event == {"type": "notice", "text": "oops", "level": "error"}


class TestStatusUpdates:
    def test_update_status_state(self, bridge: SubscribedBridge):
        bridge.update_status(state="Thinking")
        event = bridge.drain_nowait()
        assert event is not None
        assert event["type"] == "status"
        assert event["state"] == "Thinking"

    def test_update_status_tps(self, bridge: SubscribedBridge):
        bridge.update_status(tps=42.678)
        event = bridge.drain_nowait()
        assert event is not None
        assert event["type"] == "status"
        assert event["tps"] == 42.7

    def test_update_status_memory(self, bridge: SubscribedBridge):
        bridge.update_status(memory={"index_lines": 10, "user_lines": 3, "docs_count": 5})
        event = bridge.drain_nowait()
        assert event is not None
        assert event["type"] == "status"
        assert event["memory"] == {"index_lines": 10, "user_lines": 3, "docs_count": 5}

    def test_set_turn(self, bridge: SubscribedBridge):
        bridge.set_turn("turn_001", "code-review")
        event = bridge.drain_nowait()
        assert event == {"type": "set_turn", "turn_id": "turn_001", "skill": "code-review"}

    def test_update_tool_budget(self, bridge: SubscribedBridge):
        bridge.update_tool_budget(5, 15)
        event = bridge.drain_nowait()
        assert event == {"type": "tool_budget", "used": 5, "total": 15}


class TestTurnLifecycle:
    def test_prepare_turn(self, bridge: SubscribedBridge):
        bridge.prepare_turn(turn_number=3)
        event = bridge.drain_nowait()
        assert event == {"type": "turn_start", "turn_number": 3}

    def test_present_turn_response(self, bridge: SubscribedBridge):
        bridge.present_turn_response("Here's the answer.", title="model-x", next_steps=["Do X", "Do Y"])
        event = bridge.drain_nowait()
        assert event is not None
        assert event["type"] == "turn_response"
        assert event["content"] == "Here's the answer."
        assert event["title"] == "model-x"
        assert event["next_steps"] == ["Do X", "Do Y"]

    def test_present_turn_response_defaults(self, bridge: SubscribedBridge):
        bridge.present_turn_response("Answer")
        event = bridge.drain_nowait()
        assert event is not None
        assert event["title"] == "Agent"
        assert event["next_steps"] == []


class TestToolTerminals:
    def test_create_streaming_terminal(self, bridge: SubscribedBridge):
        bridge.create_streaming_terminal("call_abc", "read_file", "src/main.py")
        event = bridge.drain_nowait()
        assert event == {
            "type": "tool_start",
            "tool_call_id": "call_abc",
            "name": "read_file",
            "target": "src/main.py",
        }

    def test_stream_to_terminal(self, bridge: SubscribedBridge):
        bridge.stream_to_terminal("call_abc", "file contents here")
        event = bridge.drain_nowait()
        assert event == {
            "type": "tool_stdout",
            "tool_call_id": "call_abc",
            "text": "file contents here",
        }

    def test_print_tool_call(self, bridge: SubscribedBridge):
        bridge.print_tool_call("read_file", "src/main.py", "success", "call_abc")
        event = bridge.drain_nowait()
        assert event == {
            "type": "tool_end",
            "name": "read_file",
            "target": "src/main.py",
            "status": "success",
            "tool_call_id": "call_abc",
        }


class TestStreamingPanels:
    def test_stream_begin(self, bridge: SubscribedBridge):
        bridge.stream_begin("Thinking", kind="thinking", style="dim")
        event = bridge.drain_nowait()
        assert event == {"type": "block_start", "title": "Thinking", "kind": "thinking", "style": "dim"}

    def test_stream_chunk(self, bridge: SubscribedBridge):
        bridge.stream_chunk("Hello ")
        event = bridge.drain_nowait()
        assert event == {"type": "chunk", "text": "Hello "}

    def test_stream_finalize(self, bridge: SubscribedBridge):
        bridge.stream_finalize()
        event = bridge.drain_nowait()
        assert event == {"type": "block_end"}


class TestMiscellaneous:
    def test_end_work_group(self, bridge: SubscribedBridge):
        bridge.end_work_group()
        event = bridge.drain_nowait()
        assert event == {"type": "work_group_end"}

    def test_print_simple_telemetry(self, bridge: SubscribedBridge):
        bridge.print_simple_telemetry({"tps": 12.5, "duration": 3.2})
        event = bridge.drain_nowait()
        assert event is not None
        assert event["type"] == "telemetry"
        assert event["telemetry"]["tps"] == 12.5
        assert bridge.drain_nowait() is None

    def test_print_simple_telemetry_emits_ctx_pct(self, bridge: SubscribedBridge):
        telemetry = {"tps": 12.5, "prompt_tokens": 4000, "context_limit": 16000}
        bridge.print_simple_telemetry(telemetry)
        assert bridge.drain_nowait() == {"type": "telemetry", "telemetry": telemetry}
        status = bridge.drain_nowait()
        assert status == {"type": "status", "ctx_pct": 25.0}
        assert bridge.snapshot()["status"]["ctxPct"] == 25.0

    def test_print_simple_telemetry_skips_ctx_without_limit(self, bridge: SubscribedBridge):
        telemetry = {"tps": 12.5, "prompt_tokens": 4000, "context_limit": 0}
        bridge.print_simple_telemetry(telemetry)
        assert bridge.drain_nowait() == {"type": "telemetry", "telemetry": telemetry}
        assert bridge.drain_nowait() is None

    def test_queue_empty_returns_none(self, bridge: SubscribedBridge):
        assert bridge.drain_nowait() is None


class TestStatusContextManager:
    def test_status_pushes_and_pops(self, bridge: SubscribedBridge):
        bridge.update_status(state="Idle")
        bridge.drain_nowait()  # consume the Idle event

        with bridge.status("Indexing"):
            ev1 = bridge.drain_nowait()
            assert ev1 is not None
            assert ev1["state"] == "Indexing"

        ev2 = bridge.drain_nowait()
        assert ev2 is not None
        assert ev2["state"] == "Idle"


class TestAsyncDrain:
    @pytest.mark.asyncio
    async def test_drain_blocks_until_event(self, bridge: SubscribedBridge):
        async def _put_later():
            await asyncio.sleep(0.05)
            bridge.info("delayed")

        asyncio.create_task(_put_later())
        event = await bridge.drain()
        assert event["type"] == "notice"
        assert event["text"] == "delayed"


class TestApprovalGate:
    def test_request_tool_approval_event(self, bridge: SubscribedBridge):
        bridge.request_tool_approval(
            "call_123", "run_bash_command", "ls -la", {"command": "ls -la"}
        )
        event = bridge.drain_nowait()
        assert event == {
            "type": "approval_request",
            "tool_call_id": "call_123",
            "name": "run_bash_command",
            "target": "ls -la",
            "arguments": {"command": "ls -la"},
        }

    def test_request_tool_approval_event_with_diff(self, bridge: SubscribedBridge):
        fake_diff = "--- a/test.py\n+++ b/test.py\n@@ -1 +1 @@\n-old\n+new"
        bridge.request_tool_approval(
            "call_diff_1", "write_file", "test.py", {"path": "test.py"}, diff=fake_diff
        )
        event = bridge.drain_nowait()
        assert event == {
            "type": "approval_request",
            "tool_call_id": "call_diff_1",
            "name": "write_file",
            "target": "test.py",
            "arguments": {"path": "test.py"},
            "diff": fake_diff,
        }

    @pytest.mark.asyncio
    async def test_wait_and_resolve_approval_approve(self, bridge: SubscribedBridge):
        bridge.request_tool_approval("call_123", "run_bash_command", "ls", {})
        
        async def _resolve_later():
            await asyncio.sleep(0.02)
            bridge.resolve_approval("call_123", "approve")

        asyncio.create_task(_resolve_later())
        decision = await bridge.wait_for_approval("call_123")
        assert decision == "approve"

    @pytest.mark.asyncio
    async def test_wait_and_resolve_approval_reject(self, bridge: SubscribedBridge):
        bridge.request_tool_approval("call_456", "run_bash_command", "rm -rf", {})

        async def _resolve_later():
            await asyncio.sleep(0.02)
            bridge.resolve_approval("call_456", "reject")

        asyncio.create_task(_resolve_later())
        decision = await bridge.wait_for_approval("call_456")
        assert decision == "reject"

    @pytest.mark.asyncio
    async def test_wait_for_approval_unknown_id(self, bridge: SubscribedBridge):
        decision = await bridge.wait_for_approval("unknown_id")
        assert decision == "reject"
