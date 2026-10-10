# Citrine
# src/audio/stt_engine.py
# Purpose: Single source of truth for Speech-to-Text daemon IPC protocol contracts
#          (`STTIPCMessage`, `parse_stt_ipc_message()`, `format_stt_ipc_message()`).
#          Runs Whisper in an isolated daemon process to prevent GIL blocking.

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, TypedDict

from src.core.boot import is_stt_available
from src.core.paths import WORKSPACE_ROOT, get_logs_dir

logger = logging.getLogger("citrine.stt")

# --- Speech-to-Text IPC Protocol Contracts ---

STTStatusType = Literal["ready", "listening", "stopped"]
STTCommand = Literal["START", "STOP", "QUIT"]

CMD_START: STTCommand = "START"
CMD_STOP: STTCommand = "STOP"
CMD_QUIT: STTCommand = "QUIT"


class STTStatusMessage(TypedDict):
    """Status lifecycle event emitted by the STT daemon over stdout."""

    type: Literal["status"]
    status: STTStatusType | str


class STTTranscriptionMessage(TypedDict):
    """Transcription event containing recognized speech emitted by the STT daemon."""

    type: Literal["transcription"]
    text: str


class STTErrorMessage(TypedDict):
    """Error event emitted by the STT daemon when capture or inference fails."""

    type: Literal["error"]
    message: str


STTIPCMessage = STTStatusMessage | STTTranscriptionMessage | STTErrorMessage


def parse_stt_ipc_message(raw: str | dict[str, Any]) -> STTIPCMessage | None:
    """Parse and validate a raw JSON string or dictionary against STTIPCMessage contracts.

    Returns the conforming message dictionary, or None if malformed or unrecognized.
    """
    if isinstance(raw, str):
        line = raw.strip()
        if not line:
            return None
        try:
            data = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
    elif isinstance(raw, dict):
        data = raw
    else:
        return None

    if not isinstance(data, dict):
        return None

    msg_type = data.get("type")
    if msg_type == "status":
        status_val = data.get("status")
        if isinstance(status_val, str) and status_val:
            return data  # type: ignore[return-value]
    elif msg_type == "transcription":
        text_val = data.get("text")
        if isinstance(text_val, str):
            return data  # type: ignore[return-value]
    elif msg_type == "error":
        err_val = data.get("message")
        if isinstance(err_val, str):
            return data  # type: ignore[return-value]

    return None


def format_stt_ipc_message(message: STTIPCMessage | Mapping[str, Any]) -> str:
    """Serialize an STT IPC message to a single line JSON string with trailing newline."""
    return json.dumps(message) + "\n"


def make_status_message(status: STTStatusType | str) -> STTStatusMessage:
    """Construct an STTStatusMessage payload."""
    return {"type": "status", "status": status}


def make_transcription_message(text: str) -> STTTranscriptionMessage:
    """Construct an STTTranscriptionMessage payload."""
    return {"type": "transcription", "text": text}


def make_error_message(message: str) -> STTErrorMessage:
    """Construct an STTErrorMessage payload."""
    return {"type": "error", "message": message}


class LocalSTT:
    """Manages the background Whisper STT daemon process and IPC communication."""

    def __init__(self) -> None:
        self._is_listening = False
        self._on_text_callback: Callable[[str], None] | None = None
        self._process: subprocess.Popen | None = None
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
        """Launch STT daemon in an isolated process to protect the asyncio loop."""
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

                msg = parse_stt_ipc_message(line)
                if not msg:
                    continue

                if msg["type"] == "status":
                    if msg["status"] == "ready":
                        self._ready.set()
                        logger.info("STT Server is ready.")
                    elif msg["status"] == "listening":
                        logger.debug("STT Server is listening.")
                elif msg["type"] == "transcription":
                    text = msg["text"].strip()
                    if text and self._on_text_callback:
                        self._on_text_callback(text)
                elif msg["type"] == "error":
                    logger.error(f"STT Server Error: {msg['message']}")
            except Exception as e:
                logger.error(f"STT read loop error: {e}")
                break

    def start(self, on_text_callback: Callable[[str], None] | None = None) -> None:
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
                    self._process.stdin.write(f"{CMD_START}\n")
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
                    self._process.stdin.write(f"{CMD_STOP}\n")
                    self._process.stdin.flush()
                except Exception as e:
                    logger.error(f"Failed to send STOP: {e}")

    def shutdown(self) -> None:
        """Explicitly terminate background server process and release resources."""
        with self._lock:
            if not self._process:
                return
            try:
                logger.info("Sending QUIT signal to STT Server...")
                if self._process.stdin:
                    self._process.stdin.write(f"{CMD_QUIT}\n")
                    self._process.stdin.flush()
                self._process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                logger.warning(
                    "STT Server failed to exit gracefully. Force killing..."
                )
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
_stt_instance: LocalSTT | None = None


def get_stt() -> LocalSTT:
    """Return the shared LocalSTT instance, creating it on first call."""
    global _stt_instance
    if _stt_instance is None:
        _stt_instance = LocalSTT()
    return _stt_instance


__all__ = [
    "CMD_QUIT",
    "CMD_START",
    "CMD_STOP",
    "LocalSTT",
    "STTCommand",
    "STTErrorMessage",
    "STTIPCMessage",
    "STTStatusMessage",
    "STTStatusType",
    "STTTranscriptionMessage",
    "format_stt_ipc_message",
    "get_stt",
    "make_error_message",
    "make_status_message",
    "make_transcription_message",
    "parse_stt_ipc_message",
]
