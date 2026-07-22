# Citrine v0.2.0
# tests/ui/test_status_context.py
# Version: 1
import threading
from unittest.mock import MagicMock

from src.ui.bridge import UIBridgeMixin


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
        self.call_from_thread = MagicMock()


def test_status_context_restores_previous_state():
    """The context must restore what it replaced, not force Idle: a daemon
    status like Dreaming set before the context opened would otherwise be
    wiped when the context exits."""
    app = MockApp()
    app._status_bar.state = "Dreaming"

    with app.status("Loading skill..."):
        assert app._status_bar.state == "Loading skill..."

    assert app._status_bar.state == "Dreaming"


def test_status_context_blank_message_defaults_to_working():
    app = MockApp()
    with app.status("   "):
        assert app._status_bar.state == "Working"
    assert app._status_bar.state == "Idle"
