# Citrine v0.1.5
# tests/ui/test_bridge_adversarial.py
# Version: 1
import pytest
import asyncio
import threading
from unittest.mock import patch, MagicMock
from src.ui.bridge import UIBridgeMixin

class MockApp(UIBridgeMixin):
    def __init__(self):
        self._timeline = MagicMock()
        self._panel = MagicMock()
        self._status_bar = MagicMock()
        self._active_stream = None
        self._user_scrolled_up = False
        self._last_scroll_time = 0.0
        self.turn_count = 1
        self._main_thread_id = threading.get_ident()
        self.call_from_thread = MagicMock()

def test_invoke_from_dead_thread():
    """
    Risk: TUI lifecycle teardown races. If `_invoke` is called by a background 
    thread AFTER textual has shut down (meaning `call_from_thread` throws), 
    we want to ensure this is either handled or exposed.
    In the current codebase, it isn't handled and throws an error, killing the daemon loop.
    """
    app = MockApp()
    # Mock call_from_thread to raise an exception simulating closed event loop
    app.call_from_thread.side_effect = RuntimeError("Event loop is closed")
    
    # Simulate being in a different thread
    app._main_thread_id = threading.get_ident() + 1
    
    # If a background task tries to stream after TUI teardown, it crashes
    with pytest.raises(RuntimeError, match="Event loop is closed"):
        app.info("Test message")

def test_missing_timeline_mount_crash():
    """
    Risk: Uninitialized UI state. If a daemon message arrives before the DOM is fully mounted 
    (meaning `_timeline` is None), `_timeline.mount()` will throw AttributeError, or if it checks, 
    the message is completely dropped/lost.
    """
    app = MockApp()
    app._timeline = None # DOM not ready
    
    # This shouldn't crash, but it means the message is dropped entirely
    # The vulnerability is silent data loss on early logs.
    app.info("This log is silently dropped before UI mount")

def test_active_stream_race_condition():
    """
    Risk: Unawaited coroutines / TUI teardown races.
    If `stream_chunk` runs concurrently with `stream_finalize` on the same active_stream, 
    there's a risk of appending to a finalized/removed stream.
    """
    app = MockApp()
    # Force _invoke to run inline for testing
    app._invoke = lambda f, *args, **kwargs: f(*args, **kwargs)
    
    app.stream_begin("Agent")
    stream = app._active_stream
    stream.content = ""
    stream.finalize_stream = MagicMock()
    stream.remove = MagicMock()
    
    app.stream_chunk("Chunk 1")
    app.stream_finalize()
    
    # stream is finalized, active_stream is None
    assert app._active_stream is None
    
    # Background task accidentally sends late chunk
    # This currently doesn't crash, but silently drops the chunk because _active_stream is None.
    # Silent data loss vulnerability.
    app.stream_chunk("Late chunk")
    assert stream.content == "Chunk 1"
