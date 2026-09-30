# Citrine v0.5.0
# tests/tui/test_stt_controller.py
# Purpose: Regression tests for STT UI Controller, toggle lifecycle, and transcription text insertion.

from unittest.mock import MagicMock, patch

import pytest

from src.tui.controllers.stt_controller import STTController


@pytest.fixture
def mock_app():
    app = MagicMock()
    app._history_input = MagicMock()
    app._history_input.value = "Existing prompt"
    return app


@pytest.fixture
def mock_button():
    btn = MagicMock()
    btn.variant = "default"
    btn.label = "🎙️"
    return btn


def test_stt_controller_toggle_start(mock_app, mock_button):
    """Verify toggling STT on starts listening, sets UI state, and launches interval timer."""
    mock_stt = MagicMock()

    controller = STTController(mock_app)
    assert not controller.is_recording

    with patch("src.tui.controllers.stt_controller.is_stt_available", return_value=True), \
         patch("src.audio.stt_engine.get_stt", return_value=mock_stt):
        controller.toggle(mock_button)

        assert controller.is_recording
        assert mock_button.variant == "error"
        assert mock_button.label == "🛑"
        mock_button.add_class.assert_called_with("stt-recording")
        mock_app.update_status.assert_called_with("Listening...")
        mock_app.set_interval.assert_called_once()
        assert controller._pulse_timer is not None
        mock_stt.start.assert_called_once()


def test_stt_controller_toggle_stop(mock_app, mock_button):
    """Verify toggling STT off stops listening, resets UI, and cancels pulse timer."""
    mock_stt = MagicMock()

    controller = STTController(mock_app)
    controller._is_recording = True
    mock_timer = MagicMock()
    controller._pulse_timer = mock_timer

    with patch("src.tui.controllers.stt_controller.is_stt_available", return_value=True), \
         patch("src.audio.stt_engine.get_stt", return_value=mock_stt):
        controller.toggle(mock_button)

        assert not controller.is_recording
        mock_stt.stop.assert_called_once()
        mock_timer.stop.assert_called_once()
        assert controller._pulse_timer is None
        assert mock_button.variant == "default"
        assert mock_button.label == "🎙️"
        mock_button.remove_class.assert_any_call("stt-recording")
        mock_button.remove_class.assert_any_call("stt-recording-pulse")
        mock_app.update_status.assert_called_with("Idle")


def test_stt_controller_toggle_when_unavailable(mock_app, mock_button):
    """Verify toggle notifies user and exits cleanly if voice dependencies are missing."""
    controller = STTController(mock_app)

    with patch("src.tui.controllers.stt_controller.is_stt_available", return_value=False), \
         patch("src.audio.stt_engine.get_stt") as mock_get_stt:
        controller.toggle(mock_button)

        assert not controller.is_recording
        mock_app.notify.assert_called_once()
        mock_get_stt.assert_not_called()
        mock_button.add_class.assert_not_called()


def test_stt_controller_handle_transcription(mock_app):
    """Verify received transcription is appended to the prompt history input."""
    controller = STTController(mock_app)
    mock_app._history_input.value = "Create a"

    controller.handle_transcription("new file called test.py")

    assert mock_app._history_input.value == "Create a new file called test.py"
    mock_app._history_input.action_cursor_line_end.assert_called_once()
