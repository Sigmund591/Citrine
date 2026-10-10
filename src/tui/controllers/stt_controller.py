# Citrine
# src/tui/controllers/stt_controller.py
# Purpose: Single source of truth for voice recording state (`STTController.is_recording`)
#          and Speech-to-Text transcription handling controller for the Textual TUI.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from src.core.boot import is_stt_available

if TYPE_CHECKING:
    from textual.widgets import Button

    from src.tui.app import CitrineOS

logger = logging.getLogger("citrine.stt")


class STTController:
    """Controls Speech-to-Text recording toggle, pulsing button timer, and transcription handling."""

    def __init__(self, app: CitrineOS):
        self.app = app
        self._pulse_timer = None
        self._is_recording = False

    @property
    def is_recording(self) -> bool:
        """Return True if UI is currently recording voice."""
        return self._is_recording

    def toggle(self, button: Button) -> None:
        """Toggle STT recording state and update UI button appearance/pulsing."""
        if not is_stt_available():
            self.app.notify(
                "Voice dependencies not installed. Install with: pip install -e '.[voice]'",
                severity="warning",
            )
            return

        from src.audio.stt_engine import get_stt

        stt = get_stt()

        if self._is_recording:
            self._is_recording = False
            stt.stop()
            if self._pulse_timer:
                self._pulse_timer.stop()
                self._pulse_timer = None
            button.variant = "default"
            button.label = "🎙️"
            button.remove_class("stt-recording")
            button.remove_class("stt-recording-pulse")
            self.app.update_status("Idle")
        else:
            self._is_recording = True
            button.variant = "error"
            button.label = "🛑"
            button.add_class("stt-recording")

            def toggle_pulse() -> None:
                try:
                    btn = self.app.query_one("#stt-toggle")
                    if btn.has_class("stt-recording-pulse"):
                        btn.remove_class("stt-recording-pulse")
                    else:
                        btn.add_class("stt-recording-pulse")
                except Exception:
                    pass

            self._pulse_timer = self.app.set_interval(0.75, toggle_pulse)
            self.app.update_status("Listening...")

            def on_transcription(text: str) -> None:
                self.app.call_from_thread(self.handle_transcription, text)

            stt.start(on_transcription)

    def handle_transcription(self, text: str) -> None:
        """Handle transcribed text from worker thread and append to the active prompt input."""
        logger.debug(f"Received transcription in UI thread: '{text}'")
        history_input = getattr(self.app, "_history_input", None)
        if history_input:
            current = history_input.value
            history_input.value = f"{current} {text}".strip()
            history_input.action_cursor_line_end()
