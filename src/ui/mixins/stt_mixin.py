# Citrine v0.2.0
# src/ui/mixins/stt_mixin.py
# Purpose: Owns the Speech-to-Text (STT) toggle button, pulsing timer, and transcription handling.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable, Protocol

if TYPE_CHECKING:
    from textual.app import App
    from textual.widgets import Button
    from src.ui.widgets.history_input import HistoryInput

    class _STTHost(Protocol):
        _history_input: HistoryInput | None
        _stt_pulse_timer: Any

        def update_status(self, state: str | None = None, tps: float | None = None, ctx_pct: float | None = None) -> None: ...
        def query_one(self, selector: str) -> Any: ...
        def set_interval(self, interval: float, callback: Callable) -> Any: ...
        def call_from_thread(self, fn: Callable, *args: Any, **kwargs: Any) -> Any: ...
        def _handle_transcription(self, text: str) -> None: ...

    BaseClass = App
else:
    BaseClass = object

logger = logging.getLogger("citrine.stt")


class STTMixin(BaseClass):
    """Mixin providing Speech-to-Text (STT) UI integration and transcription callbacks."""

    _stt_pulse_timer = None

    def _handle_stt_toggle(self: _STTHost, button: Button) -> None:
        """Toggle STT recording state and update UI button appearance/pulsing."""
        from src.audio.stt_engine import get_stt

        log = logging.getLogger("citrine.stt_debug")
        stt = get_stt()
        log.info(f"Button pressed. Current is_listening: {stt._is_listening}")

        if stt._is_listening:
            log.info("Attempting to stop listening...")
            stt.stop_listening()
            if self._stt_pulse_timer:
                self._stt_pulse_timer.stop()
                self._stt_pulse_timer = None
            button.variant = "default"
            button.label = "🎙️"
            button.remove_class("stt-recording")
            button.remove_class("stt-recording-pulse")
            self.update_status("Idle")
            log.info("UI updated to Idle.")
        else:
            log.info("Attempting to start listening...")
            button.variant = "error"
            button.label = "🛑"
            button.add_class("stt-recording")

            def toggle_pulse() -> None:
                try:
                    btn = self.query_one("#stt-toggle")
                    if btn.has_class("stt-recording-pulse"):
                        btn.remove_class("stt-recording-pulse")
                    else:
                        btn.add_class("stt-recording-pulse")
                except Exception:
                    pass

            self._stt_pulse_timer = self.set_interval(0.75, toggle_pulse)
            self.update_status("Listening...")

            def on_transcription(text: str) -> None:
                self.call_from_thread(self._handle_transcription, text)

            stt.start_listening(on_transcription)
            log.info("UI updated to Listening.")

    def _handle_transcription(self: _STTHost, text: str) -> None:
        """Handle transcribed text from worker thread and append to the active prompt input."""
        logger.debug(f"Received transcription in UI thread: '{text}'")
        if hasattr(self, "_history_input") and self._history_input:
            current = self._history_input.value
            self._history_input.value = f"{current} {text}".strip()
            self._history_input.action_cursor_line_end()
