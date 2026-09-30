# Citrine v0.5.0
# src/audio/stt_engine.py
# Purpose: Handles speech-to-text using Whisper, running in a separate daemon process to prevent GIL blocking.

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from src.core.boot import is_stt_available
from src.core.paths import WORKSPACE_ROOT, get_logs_dir

logger = logging.getLogger("citrine.stt")


class LocalSTT:
    """Manages the background Whisper STT daemon process and IPC communication."""

    def __init__(self) -> None:
        self._is_listening = False
        self._on_text_callback: Optional[Callable[[str], None]] = None
        self._process: Optional[subprocess.Popen] = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._server_log = None

        # Check for optional voice dependencies via boot capability check
        if not is_stt_available():
            logger.info(
                "STT disabled: missing package 'RealtimeSTT'. "
                "Install with: pip install -e '.[voice]'"
            )
            return

        # Pre-warm the engine in the background by starting the daemon process
        threading.Thread(
            target=self._start_server, daemon=True, name="STT_Warmup"
        ).start()

    @property
    def is_listening(self) -> bool:
        """Return True if push-to-talk recording is currently active."""
        return self._is_listening

    def _start_server(self) -> None:
        """Launch STT daemon in an isolated process to protect the asyncio event loop."""
        with self._lock:
            if self._process is not None:
                return
            try:
                server_path = Path(__file__).parent / "stt_server.py"
                log_dir = get_logs_dir(WORKSPACE_ROOT)
                log_dir.mkdir(parents=True, exist_ok=True)
                self._server_log = open(log_dir / "stt_server.log", "w")
                self._process = subprocess.Popen(
                    [sys.executable, str(server_path)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=self._server_log,
                    text=True,
                    bufsize=1,
                    env=os.environ.copy(),
                )
                threading.Thread(
                    target=self._read_loop, daemon=True, name="STT_Reader"
                ).start()
            except Exception as e:
                logger.error(f"Failed to start STT server: {e}")

    def _read_loop(self) -> None:
        """Read and dispatch JSON status and transcription events from daemon stdout."""
        process = self._process
        if not process or not process.stdout:
            return

        while True:
            try:
                line = process.stdout.readline()
                if not line:
                    break

                try:
                    msg = json.loads(line.strip())
                    msg_type = msg.get("type")

                    if msg_type == "status" and msg.get("status") == "ready":
                        self._ready.set()
                        logger.info("STT Server is ready.")
                    elif msg_type == "transcription":
                        text = msg.get("text", "").strip()
                        if text and self._on_text_callback:
                            self._on_text_callback(text)
                    elif msg_type == "error":
                        logger.error(f"STT Server Error: {msg.get('message')}")
                except json.JSONDecodeError:
                    pass
            except Exception as e:
                logger.error(f"STT read loop error: {e}")
                break

    def start(self, on_text_callback: Optional[Callable[[str], None]] = None) -> None:
        """Start recording in Push-To-Talk mode."""
        if self._is_listening:
            return
        if self._process is None and not self._ready.is_set():
            logger.warning("STT not available (voice packages not installed).")
            return

        self._is_listening = True
        if on_text_callback is not None:
            self._on_text_callback = on_text_callback

        with self._lock:
            if self._process and self._process.stdin:
                try:
                    self._process.stdin.write("START\n")
                    self._process.stdin.flush()
                except Exception as e:
                    logger.error(f"Failed to send START: {e}")
                    self._is_listening = False

    def stop(self) -> None:
        """Stop recording and trigger transcription of buffered audio."""
        self._is_listening = False
        with self._lock:
            if self._process and self._process.stdin:
                try:
                    self._process.stdin.write("STOP\n")
                    self._process.stdin.flush()
                except Exception as e:
                    logger.error(f"Failed to send STOP: {e}")

    # Backward-compatible aliases
    start_listening = start
    stop_listening = stop

    def shutdown(self) -> None:
        """Explicitly terminate background server process and release resources."""
        with self._lock:
            if not self._process:
                return
            try:
                logger.info("Sending QUIT signal to STT Server...")
                if self._process.stdin:
                    self._process.stdin.write("QUIT\n")
                    self._process.stdin.flush()
                self._process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                logger.warning("STT Server failed to exit gracefully. Force killing...")
                self._process.kill()
            except Exception as e:
                logger.error(f"Error during explicit STT shutdown: {e}")
            finally:
                if self._server_log:
                    try:
                        self._server_log.close()
                    except Exception:
                        pass
                    self._server_log = None
                self._process = None
                self._is_listening = False


# Lazy singleton: the STT subprocess is spawned on first get_stt() call
_stt_instance: Optional[LocalSTT] = None


def get_stt() -> LocalSTT:
    """Return the shared LocalSTT instance, creating it on first call."""
    global _stt_instance
    if _stt_instance is None:
        _stt_instance = LocalSTT()
    return _stt_instance
