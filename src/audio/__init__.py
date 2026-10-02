# Citrine
# src/audio/__init__.py
# Purpose: Audio domain package facade — STT/TTS contracts and engine lifecycles.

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
from src.audio.tts_engine import (
    _TTS_CACHE,
    KokoroTTS,
    TTSChunkResult,
    TTSEngine,
    _prewarm_tts,
    _tts_cache_get,
    _tts_cache_key,
    _tts_cache_put,
    prewarm_tts,
    tts,
)

__all__ = [
    "CMD_QUIT",
    "CMD_START",
    "CMD_STOP",
    "_TTS_CACHE",
    "KokoroTTS",
    "LocalSTT",
    "STTCommand",
    "STTErrorMessage",
    "STTIPCMessage",
    "STTStatusMessage",
    "STTStatusType",
    "STTTranscriptionMessage",
    "TTSChunkResult",
    "TTSEngine",
    "_prewarm_tts",
    "_tts_cache_get",
    "_tts_cache_key",
    "_tts_cache_put",
    "format_stt_ipc_message",
    "get_stt",
    "make_error_message",
    "make_status_message",
    "make_transcription_message",
    "parse_stt_ipc_message",
    "prewarm_tts",
    "tts",
]

