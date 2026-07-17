# Citrine v0.2.0
# src/audio/stt_engine.py
# Version: 1
# Purpose: Handles speech-to-text using Whisper, running in a separate daemon process to prevent GIL blocking.

import threading
import logging
from typing import Callable, Optional
import subprocess
import sys
import json
from pathlib import Path
import os

logger = logging.getLogger("citrine.stt")


class LocalSTT:
    def __init__(self):
        self._is_listening = False
        self._on_text_callback = None
        self._process = None
        self._ready = threading.Event()
        self._lock = threading.Lock()

        # Probe for STT packages before pre-warming the daemon process.
        # If the [voice] extras group isn't installed, skip silently.
        try:
            import importlib
            importlib.import_module("RealtimeSTT")
        except ImportError:
            logger.info(
                "STT disabled: missing package 'RealtimeSTT'. "
                "Install with: pip install -e '.[voice]'"
            )
            return

        # Pre-warm the engine in the background by starting the daemon process
        threading.Thread(
            target=self._start_server, daemon=True, name="STT_Warmup"
        ).start()

    def _start_server(self):
        with self._lock:
            if self._process is not None:
                return
            try:
                server_path = Path(__file__).parent / "stt_server.py"
                env = os.environ.copy()
                # Launch STT in a completely isolated process to protect the Textual asyncio event loop from GIL lockups
                log_dir = Path(".citrine") / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                self._server_log = open(log_dir / "stt_server.log", "w")
                self._process = subprocess.Popen(
                    [sys.executable, str(server_path)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=self._server_log,
                    text=True,
                    bufsize=1,
                    env=env,
                )
                threading.Thread(
                    target=self._read_loop, daemon=True, name="STT_Reader"
                ).start()
            except Exception as e:
                logger.error(f"Failed to start STT server: {e}")

    def _read_loop(self):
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
                        text = msg.get("text", "")
                        self._process_text(text)
                    elif msg_type == "error":
                        logger.error(f"STT Server Error: {msg.get('message')}")
                        log_dir = Path(".citrine") / "logs"
                        log_dir.mkdir(parents=True, exist_ok=True)
                        with open(log_dir / "stt_init_error.txt", "w") as f:
                            f.write(f"STT Server Error: {msg.get('message')}\n")
                except json.JSONDecodeError:
                    pass
            except Exception as e:
                logger.error(f"STT read loop error: {e}")
                break

    def start_listening(self, on_text_callback: Callable[[str], None]):
        """Starts the microphone and processing loop in Push-To-Talk mode."""
        if self._is_listening:
            return
        if self._process is None and not self._ready.is_set():
            logger.warning("STT not available (voice packages not installed).")
            return

        self._is_listening = True
        self._on_text_callback = on_text_callback

        def _send_start():
            # Wait until the daemon is fully loaded
            if not self._ready.is_set():
                self._ready.wait(timeout=15.0)
            with self._lock:
                if self._process and self._process.stdin:
                    try:
                        self._process.stdin.write("START\n")
                        self._process.stdin.flush()
                    except Exception as e:
                        logger.error(f"Failed to send START: {e}")
                        self._is_listening = False

        threading.Thread(target=_send_start, daemon=True).start()

    def _process_text(self, text: str):
        log_dir = Path(".citrine") / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "stt_debug.txt", "a") as f:
            f.write(
                f"[_process_text] Received: '{text}' | Callback exists: {bool(self._on_text_callback)}\n"
            )
        if text.strip() and self._on_text_callback:
            self._on_text_callback(text.strip())

    def stop_listening(self):
        """Stops the microphone and transcribes whatever was recorded."""
        self._is_listening = False

        def _send_stop():
            with self._lock:
                if self._process and self._process.stdin:
                    try:
                        if self._process.stdin:
                            self._process.stdin.write("STOP\n")
                            self._process.stdin.flush()
                    except Exception as e:
                        logger.error(f"Failed to send STOP: {e}")

        threading.Thread(target=_send_stop, daemon=True).start()

    def shutdown(self):
        """Explicitly terminates the background server process and releases resources."""
        with self._lock:
            if not self._process:
                return
            try:
                logger.info("Sending QUIT signal to STT Server...")
                if self._process.stdin:
                    self._process.stdin.write("QUIT\n")
                    self._process.stdin.flush()
                # Give it a moment to die gracefully
                self._process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                logger.warning("STT Server failed to exit gracefully. Force killing...")
                self._process.kill()
            except Exception as e:
                logger.error(f"Error during explicit STT shutdown: {e}")
            finally:
                if hasattr(self, "_server_log") and self._server_log:
                    self._server_log.close()
                self._process = None
                self._is_listening = False

    def __del__(self):
        # Fallback safeguard only
        try:
            self.shutdown()
        except:
            pass


# Lazy singleton: the STT subprocess is only spawned on first get_stt() call
# (i.e., when the user first presses the PTT button), not on module import.
_stt_instance: "LocalSTT | None" = None


def get_stt() -> "LocalSTT":
    """Return the shared LocalSTT instance, creating it on first call."""
    global _stt_instance
    if _stt_instance is None:
        _stt_instance = LocalSTT()
    return _stt_instance
