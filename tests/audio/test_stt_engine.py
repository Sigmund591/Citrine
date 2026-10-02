# Citrine v0.5.0
# tests/audio/test_stt_engine.py
# Purpose: Regression test suite for Speech-to-Text engine, IPC protocol, and lifecycle.

import json
import subprocess
import time
from unittest.mock import MagicMock, mock_open, patch

import pytest

import src.audio.stt_engine as stt_module
from src.audio.stt_engine import LocalSTT, get_stt


@pytest.fixture(autouse=True)
def reset_stt_singleton():
    """Ensure clean singleton state before and after each test."""
    stt_module._stt_instance = None
    yield
    if stt_module._stt_instance is not None:
        import contextlib
        with contextlib.suppress(Exception):
            stt_module._stt_instance.shutdown()
        stt_module._stt_instance = None


def test_stt_disabled_when_realtimesst_missing():
    """Verify LocalSTT fails gracefully when RealtimeSTT extra is not installed."""
    with patch("src.audio.stt_engine.is_stt_available", return_value=False):
        engine = LocalSTT()
        assert engine._process is None
        assert not engine._ready.is_set()
        assert not engine._is_listening

        # Attempting to start listening should log a warning and return early
        callback = MagicMock()
        engine.start_listening(callback)
        assert not engine._is_listening
        callback.assert_not_called()


def test_stt_server_spawn_and_warmup():
    """Verify LocalSTT pre-warms the daemon subprocess on initialization."""
    mock_proc = MagicMock()
    mock_proc.stdout.readline.return_value = ""

    with patch("src.audio.stt_engine.subprocess.Popen", return_value=mock_proc) as mock_popen, \
         patch("builtins.open", mock_open()):

        engine = LocalSTT()

        # Wait briefly for the STT_Warmup daemon thread to invoke _start_server
        for _ in range(50):
            if engine._process is not None:
                break
            time.sleep(0.01)

        assert engine._process is mock_proc
        assert mock_popen.called
        call_args, call_kwargs = mock_popen.call_args
        cmd = call_args[0]
        assert "stt_server.py" in str(cmd[1])
        assert call_kwargs["stdin"] == subprocess.PIPE
        assert call_kwargs["stdout"] == subprocess.PIPE

        engine.shutdown()


def test_stt_read_loop_ready_signal():
    """Verify status message 'ready' triggers the readiness event."""
    ready_json = json.dumps({"type": "status", "status": "ready"}) + "\n"
    mock_proc = MagicMock()
    mock_proc.stdout.readline.side_effect = [ready_json, ""]

    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        assert not engine._ready.is_set()

        engine._read_loop()

        assert engine._ready.is_set()


def test_stt_read_loop_transcription_dispatch():
    """Verify transcription messages trigger on_text_callback with stripped text."""
    transcription_json = json.dumps({"type": "transcription", "text": "  Hello world Citrine  "}) + "\n"
    empty_transcription = json.dumps({"type": "transcription", "text": "   "}) + "\n"
    mock_proc = MagicMock()
    mock_proc.stdout.readline.side_effect = [transcription_json, empty_transcription, ""]

    callback = MagicMock()
    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        engine._on_text_callback = callback

        engine._read_loop()

        callback.assert_called_once_with("Hello world Citrine")


def test_stt_read_loop_error_handling(caplog):
    """Verify error messages from daemon are logged via standard logger."""
    error_json = json.dumps({"type": "error", "message": "Microphone initialization failed"}) + "\n"
    mock_proc = MagicMock()
    mock_proc.stdout.readline.side_effect = [error_json, ""]

    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc

        with caplog.at_level("ERROR", logger="citrine.stt"):
            engine._read_loop()

        assert "Microphone initialization failed" in caplog.text


def test_stt_start_and_stop_listening():
    """Verify push-to-talk writes START and STOP commands to the process stdin synchronously."""
    mock_proc = MagicMock()
    mock_proc.stdin = MagicMock()
    mock_proc.stdout.readline.return_value = ""

    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        engine._ready.set()

        callback = MagicMock()
        engine.start_listening(callback)

        assert engine.is_listening
        mock_proc.stdin.write.assert_called_with("START\n")
        assert mock_proc.stdin.flush.called

        # Stop listening
        mock_proc.stdin.write.reset_mock()
        engine.stop_listening()

        assert not engine.is_listening
        mock_proc.stdin.write.assert_called_with("STOP\n")

        engine.shutdown()


def test_stt_shutdown_graceful():
    """Verify shutdown writes QUIT, waits for exit, and cleans up resources."""
    mock_proc = MagicMock()
    mock_proc.stdin = MagicMock()
    mock_server_log = MagicMock()

    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        engine._server_log = mock_server_log
        engine._is_listening = True

        engine.shutdown()

        mock_proc.stdin.write.assert_called_with("QUIT\n")
        mock_proc.stdin.flush.assert_called()
        mock_proc.wait.assert_called_with(timeout=5.0)
        assert mock_server_log.close.called
        assert engine._process is None
        assert not engine._is_listening


def test_stt_shutdown_timeout_escalates_to_kill():
    """Verify shutdown force-kills the subprocess if it hangs on QUIT."""
    mock_proc = MagicMock()
    mock_proc.stdin = MagicMock()
    mock_proc.wait.side_effect = subprocess.TimeoutExpired(cmd="QUIT", timeout=5.0)
    mock_server_log = MagicMock()

    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        engine._server_log = mock_server_log

        engine.shutdown()

        mock_proc.kill.assert_called_once()
        assert engine._process is None


def test_get_stt_lazy_singleton():
    """Verify get_stt returns and reuses the shared LocalSTT singleton."""
    with patch.object(LocalSTT, "_start_server"):
        instance_1 = get_stt()
        instance_2 = get_stt()
        assert instance_1 is instance_2
        assert isinstance(instance_1, LocalSTT)


def test_stt_ipc_message_parse_valid_frames():
    """Verify parse_stt_ipc_message correctly normalizes valid IPC frames."""
    from src.audio.stt_engine import parse_stt_ipc_message

    # Status frame
    status_raw = json.dumps({"type": "status", "status": "ready"})
    status_msg = parse_stt_ipc_message(status_raw)
    assert status_msg is not None
    assert status_msg["type"] == "status"
    assert status_msg["status"] == "ready"

    # Transcription frame
    transcription_raw = json.dumps({"type": "transcription", "text": "Testing 1 2 3"})
    transcription_msg = parse_stt_ipc_message(transcription_raw)
    assert transcription_msg is not None
    assert transcription_msg["type"] == "transcription"
    assert transcription_msg["text"] == "Testing 1 2 3"

    # Error frame
    error_raw = json.dumps({"type": "error", "message": "ALSA buffer underrun"})
    error_msg = parse_stt_ipc_message(error_raw)
    assert error_msg is not None
    assert error_msg["type"] == "error"
    assert error_msg["message"] == "ALSA buffer underrun"


def test_stt_ipc_message_parse_malformed_and_unknown():
    """Verify parse_stt_ipc_message rejects invalid or malformed payloads gracefully."""
    from src.audio.stt_engine import parse_stt_ipc_message

    assert parse_stt_ipc_message("") is None
    assert parse_stt_ipc_message("   \n") is None
    assert parse_stt_ipc_message("not json at all") is None
    assert parse_stt_ipc_message("[1, 2, 3]") is None
    assert parse_stt_ipc_message("12345") is None
    assert parse_stt_ipc_message(None) is None  # type: ignore[arg-type]

    # Unknown message type
    assert parse_stt_ipc_message(json.dumps({"type": "heartbeat"})) is None

    # Missing mandatory keys
    assert parse_stt_ipc_message(json.dumps({"type": "status"})) is None
    assert parse_stt_ipc_message(json.dumps({"type": "transcription"})) is None
    assert parse_stt_ipc_message(json.dumps({"type": "error"})) is None

    # Non-string payload fields
    assert parse_stt_ipc_message(json.dumps({"type": "status", "status": 123})) is None
    assert parse_stt_ipc_message(json.dumps({"type": "transcription", "text": ["hi"]})) is None
    assert parse_stt_ipc_message(json.dumps({"type": "error", "message": None})) is None


def test_stt_ipc_builders_and_formatting():
    """Verify message constructors and serializer round-trip cleanly."""
    from src.audio.stt_engine import (
        format_stt_ipc_message,
        make_error_message,
        make_status_message,
        make_transcription_message,
        parse_stt_ipc_message,
    )

    status_msg = make_status_message("listening")
    formatted_status = format_stt_ipc_message(status_msg)
    assert formatted_status.endswith("\n")
    assert parse_stt_ipc_message(formatted_status) == status_msg

    trans_msg = make_transcription_message("Hello from Citrine")
    formatted_trans = format_stt_ipc_message(trans_msg)
    assert formatted_trans.endswith("\n")
    assert parse_stt_ipc_message(formatted_trans) == trans_msg

    err_msg = make_error_message("Device disconnected")
    formatted_err = format_stt_ipc_message(err_msg)
    assert formatted_err.endswith("\n")
    assert parse_stt_ipc_message(formatted_err) == err_msg


def test_stt_read_loop_malformed_frames_recovery(caplog):
    """Verify read loop skips malformed frames and resumes normal event processing."""
    from src.audio.stt_engine import (
        format_stt_ipc_message,
        make_status_message,
        make_transcription_message,
    )

    ready_line = format_stt_ipc_message(make_status_message("ready"))
    valid_trans = format_stt_ipc_message(
        make_transcription_message("Processed successfully")
    )

    mock_proc = MagicMock()
    mock_proc.stdout.readline.side_effect = [
        "GARBAGE_NON_JSON\n",
        '{"type": "unknown"}\n',
        '{"type": "transcription"}\n',  # missing text
        ready_line,
        valid_trans,
        "",
    ]

    callback = MagicMock()
    with patch.object(LocalSTT, "_start_server"):
        engine = LocalSTT()
        engine._process = mock_proc
        engine._on_text_callback = callback
        assert not engine._ready.is_set()

        engine._read_loop()

        # Engine successfully recovered and recognized the ready and transcription events
        assert engine._ready.is_set()
        callback.assert_called_once_with("Processed successfully")


def test_src_audio_package_exports():
    """Verify src.audio exposes the unified STT protocol types and functions."""
    import src.audio as audio

    expected_exports = [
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
    for name in expected_exports:
        assert hasattr(audio, name), f"src.audio missing exported contract: {name}"

