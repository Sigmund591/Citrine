# Citrine v0.3.0
# src/ui/controllers/stt_controller.py
# Purpose: Speech-to-Text (STT) recording state and transcription handling controller.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from textual.widgets import Button
    from main import CitrineOS

logger = logging.getLogger("citrine.stt")


class STTController:
    """Controls Speech-to-Text recording toggle, pulsing button timer, and transcription handling."""

    def __init__(self, app: CitrineOS):
        self.app = app
        self._pulse_timer = None

    def toggle(self, button: Button) -> None:
        """Toggle STT recording state and update UI button appearance/pulsing."""
        from src.audio.stt_engine import get_stt

        log = logging.getLogger("citrine.stt_debug")
        stt = get_stt()
        log.info(f"Button pressed. Current is_listening: {stt._is_listening}")

        if stt._is_listening:
            log.info("Attempting to stop listening...")
            stt.stop_listening()
            if self._pulse_timer:
                self._pulse_timer.stop()
                self._pulse_timer = None
            button.variant = "default"
            button.label = "🎙️"
            button.remove_class("stt-recording")
            button.remove_class("stt-recording-pulse")
            self.app.update_status("Idle")
            log.info("UI updated to Idle.")
        else:
            log.info("Attempting to start listening...")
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

            stt.start_listening(on_transcription)
            log.info("UI updated to Listening.")

    def handle_transcription(self, text: str) -> None:
        """Handle transcribed text from worker thread and append to the active prompt input."""
        logger.debug(f"Received transcription in UI thread: '{text}'")
        history_input = getattr(self.app, "_history_input", None)
        if history_input:
            current = history_input.value
            history_input.value = f"{current} {text}".strip()
            history_input.action_cursor_line_end()
