# Citrine v0.6.1
# src/audio/__init__.py
# Purpose: Audio domain package facade — speech-to-text IPC contracts and engine lifecycle.

from src.audio.stt_engine import (
    CMD_QUIT,
    CMD_START,
    CMD_STOP,
    LocalSTT,
    STTCommand,
    STTErrorMessage,
    STTIPCMessage,
    STTStatusMessage,
    STTStatusType,
    STTTranscriptionMessage,
    format_stt_ipc_message,
    get_stt,
    make_error_message,
    make_status_message,
    make_transcription_message,
    parse_stt_ipc_message,
)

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
