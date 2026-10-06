# Citrine
# tests/tui/test_bridge_adversarial.py
import threading
from typing import Any
from unittest.mock import MagicMock

from textual.message import Message

import pytest

from src.tui.bridge import UIBridgeMixin


class MockApp(UIBridgeMixin):
    _timeline: Any

    def __init__(self):
        self._timeline = MagicMock()
        self._panel = MagicMock()
        self._status_bar = MagicMock()
        self._active_stream = None
        self._user_scrolled_up = False
        self._last_scroll_time = 0.0
        self.turn_count = 1
        self._main_thread_id = threading.get_ident()
        self._post_message_mock = MagicMock()

    def post_message(self, message: Message) -> bool:
        return self._post_message_mock(message)

def test_invoke_from_dead_thread():
    """
    Risk: TUI lifecycle teardown races. If a background thread calls a UI bridge
    method AFTER textual has shut down (meaning post_message throws),
    we want to ensure it propagates or is handled.
    """
    app = MockApp()
    app._post_message_mock.side_effect = RuntimeError("Event loop is closed")
    
    with pytest.raises(RuntimeError, match="Event loop is closed"):
        app.info("Test message")

def test_missing_timeline_mount_crash():
    """
    Risk: Uninitialized UI state. If a daemon message arrives before the DOM is fully mounted,
    the bridge should safely queue a message without crashing.
    """
    app = MockApp()
    app._timeline = None # DOM not ready
    
    # In Option B, this just queues a SystemNotice message and shouldn't crash.
    app.info("This log is queued before UI mount")
    app._post_message_mock.assert_called_once()

def test_active_stream_race_condition():
    """
    Risk: Unawaited coroutines / TUI teardown races.
    With Option B, the bridge is stateless and just posts messages. Race conditions
    on `_active_stream` are impossible at the bridge level because state mutation
    happens sequentially in the event loop handlers.
    """
    app = MockApp()
    
    app.stream_begin("Agent")
    assert app._post_message_mock.call_count == 1
    
    app.stream_chunk("Chunk 1")
    assert app._post_message_mock.call_count == 2
    
    app.stream_finalize()
    assert app._post_message_mock.call_count == 3

