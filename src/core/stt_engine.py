import threading
import logging
from typing import Callable, Optional

logger = logging.getLogger("citrine.stt")

class MoonshineSTT:
    def __init__(self):
        self.recorder = None
        self._is_listening = False
        self._thread = None
        self._on_text_callback = None
        self._lock = threading.Lock()
        
    def _ensure_initialized(self):
        with self._lock:
            if self.recorder is None:
                try:
                    from RealtimeSTT import AudioToTextRecorder
                    self.recorder = AudioToTextRecorder(
                        transcription_engine="moonshine",
                        model="UsefulSensors/moonshine-tiny", 
                        language="en",
                        device="cpu"
                    )
                except ImportError as e:
                    logger.error(f"Failed to import RealtimeSTT: {e}")
                except Exception as e:
                    logger.error(f"Failed to initialize STT: {e}")

    def start_listening(self, on_text_callback: Callable[[str], None]):
        """Starts the microphone and processing loop."""
        self._ensure_initialized()
        if not self.recorder:
            return
            
        if self._is_listening:
            return

        self._is_listening = True
        self._on_text_callback = on_text_callback
        
        def _listen_loop():
            try:
                while self._is_listening:
                    self.recorder.text(self._process_text)
            except Exception as e:
                if self._is_listening:
                    logger.error(f"STT loop error: {e}")
                
        self._thread = threading.Thread(target=_listen_loop, daemon=True, name="STT_Worker")
        self._thread.start()

    def _process_text(self, text: str):
        if text.strip() and self._on_text_callback and self._is_listening:
            self._on_text_callback(text.strip())

    def stop_listening(self):
        """Stops the microphone."""
        self._is_listening = False
        if self.recorder:
            try:
                self.recorder.stop()
            except Exception:
                pass

stt = MoonshineSTT()
