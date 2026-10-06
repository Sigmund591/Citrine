# Citrine
# tests/tui/test_status_context.py
import threading
from unittest.mock import MagicMock

from textual.message import Message

from src.tui.bridge import UIBridgeMixin
from src.tui.messages import StatusUpdate


def assert_status_posted(mock_post, state):
    calls = mock_post.call_args_list
    assert len(calls) > 0, "post_message not called"
    last_msg = calls[-1][0][0]
    assert isinstance(last_msg, StatusUpdate)
    assert last_msg.state == state


class MockApp(UIBridgeMixin):
    def __init__(self):
        self._timeline = MagicMock()
        self._panel = MagicMock()
        self._status_bar = MagicMock()
        self._status_bar.state = "Idle"
        self._active_stream = None
        self._user_scrolled_up = False
        self._last_scroll_time = 0.0
        self.turn_count = 1
        self._main_thread_id = threading.get_ident()
        self._post_message_mock = MagicMock()

    def post_message(self, message: Message) -> bool:
        return self._post_message_mock(message)


def test_status_context_restores_previous_state():
    """The context must restore what it replaced, not force Idle: a daemon
    status like Dreaming set before the context opened would otherwise be
    wiped when the context exits."""
    app = MockApp()
    app._status_bar.state = "Dreaming"

    with app.status("Loading skill..."):
        assert_status_posted(app._post_message_mock, "Loading skill...")

    assert_status_posted(app._post_message_mock, "Dreaming")


def test_status_context_blank_message_defaults_to_working():
    app = MockApp()
    with app.status("   "):
        assert_status_posted(app._post_message_mock, "Working")
    assert_status_posted(app._post_message_mock, "Idle")

