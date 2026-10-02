# Citrine v0.5.0
# tests/core/test_tts_engine.py
import sys
from unittest.mock import MagicMock, patch

import pytest

# Mock heavy modules before any imports happen in the test
mock_torch = MagicMock()
mock_np = MagicMock()
mock_np.bool_ = bool
mock_sd = MagicMock()
mock_kokoro = MagicMock()

sys.modules["torch"] = mock_torch
sys.modules["numpy"] = mock_np
sys.modules["sounddevice"] = mock_sd
sys.modules["kokoro"] = mock_kokoro

from src.audio.tts_engine import KokoroTTS


@pytest.fixture
def clean_tts():
    """Returns a newly instantiated KokoroTTS engine in disabled-by-default or mocked state."""
    # We patch config to avoid reading from disk
    with patch("src.core.config.get") as mock_get:
        mock_get.side_effect = lambda key, default: default
        engine = KokoroTTS()
        # Prevent it from actually starting real background threads during initialization in most tests
        engine.enabled = True
        return engine


def test_tts_initialization(clean_tts):
    """Verify default configurations are populated correctly."""
    assert clean_tts.voice == "af_heart"
    assert clean_tts.speed == 1.2
    assert clean_tts.device == "cpu"
    assert clean_tts.lang_code == "a"
    assert clean_tts.torch_threads == 4
    assert clean_tts.samplerate == 24000
    assert clean_tts.enabled is True
    assert clean_tts._initialized is False


def test_speak_disabled(clean_tts):
    """Verify speak does nothing when TTS is disabled."""
    clean_tts.enabled = False
    clean_tts.speak("Hello world")
    assert clean_tts.text_queue.empty()
    assert clean_tts._initialized is False


@patch("src.audio.tts_parser.sanitize_text")
def test_speak_enqueues_correctly(mock_sanitize, clean_tts):
    """Verify clean text is split on double newlines and enqueued."""
    mock_sanitize.return_value = "Hello world\n\nThis is paragraph two."
    
    # We mock _ensure_initialized to not launch threads during this test
    clean_tts._ensure_initialized = MagicMock()
    
    clean_tts.speak("Raw input text")
    
    assert clean_tts._ensure_initialized.call_count == 1
    assert not clean_tts._interrupt_event.is_set()
    
    # Check that chunks were split and queued
    assert clean_tts.text_queue.get_nowait() == "Hello world"
    assert clean_tts.text_queue.get_nowait() == "This is paragraph two."
    assert clean_tts.text_queue.empty()


def test_flush_semantics(clean_tts):
    """Verify flush drains both text and audio queues."""
    clean_tts.text_queue.put("Chunk 1")
    clean_tts.audio_queue.put(MagicMock())
    
    assert not clean_tts.text_queue.empty()
    assert not clean_tts.audio_queue.empty()
    
    clean_tts.flush()
    
    assert clean_tts.text_queue.empty()
    assert clean_tts.audio_queue.empty()


def test_interrupt_semantics(clean_tts):
    """Verify interrupt sets flag, flushes queues, and calls sounddevice stop."""
    clean_tts.text_queue.put("Stale text")
    clean_tts.audio_queue.put(MagicMock())
    
    clean_tts.interrupt()
    
    assert clean_tts._interrupt_event.is_set()
    assert clean_tts.text_queue.empty()
    assert clean_tts.audio_queue.empty()
    assert mock_sd.stop.call_count >= 1


def test_shutdown_semantics(clean_tts):
    """Verify shutdown signals termination, flushes, and stops playback."""
    clean_tts.text_queue.put("Stale text")
    clean_tts.worker = MagicMock()
    clean_tts.player_thread = MagicMock()
    
    clean_tts.shutdown()
    
    assert clean_tts._stop_event.is_set()
    assert clean_tts.text_queue.empty()
    assert clean_tts.worker.join.call_count == 1
    assert clean_tts.player_thread.join.call_count == 1
    assert mock_sd.stop.call_count >= 1


@patch("src.audio.tts_parser.sanitize_text")
def test_speak_raw_skips_sanitize(mock_sanitize, clean_tts):
    """Verify speak_raw() does NOT call sanitize_text — it enqueues text as-is."""
    clean_tts._ensure_initialized = MagicMock()

    clean_tts.speak_raw("Already clean text\n\nParagraph two.")

    # sanitize_text must never be called from speak_raw
    mock_sanitize.assert_not_called()

    assert clean_tts._ensure_initialized.call_count == 1
    assert clean_tts.text_queue.get_nowait() == "Already clean text"
    assert clean_tts.text_queue.get_nowait() == "Paragraph two."
    assert clean_tts.text_queue.empty()


def test_speak_raw_disabled(clean_tts):
    """Verify speak_raw does nothing when TTS is disabled."""
    clean_tts.enabled = False
    clean_tts.speak_raw("Hello world")
    assert clean_tts.text_queue.empty()
    assert clean_tts._initialized is False


def test_synthesize_wav_disabled(clean_tts):
    """Verify synthesize_wav returns None when disabled."""
    clean_tts.enabled = False
    assert clean_tts.synthesize_wav("Hello world") is None


def test_synthesize_wav_empty(clean_tts):
    """Verify synthesize_wav returns None for empty text."""
    assert clean_tts.synthesize_wav("") is None
    assert clean_tts.synthesize_wav("   \n\n  ") is None


def test_synthesize_wav_success(clean_tts):
    """Verify synthesize_wav produces valid WAV bytes from generator chunks."""
    clean_tts.pipeline = MagicMock()
    mock_chunk = MagicMock()
    clean_tts.pipeline.return_value = [("gs", "ps", mock_chunk)]

    # Setup mock_np behavior for waveform concatenation and PCM conversion
    mock_full = MagicMock()
    mock_full.size = 100
    mock_np.concatenate.return_value = mock_full
    mock_pcm = MagicMock()
    mock_pcm.tobytes.return_value = b"\x00\x00" * 100
    mock_clipped = MagicMock()
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm
    mock_np.clip.return_value = mock_clipped

    wav_bytes = clean_tts.synthesize_wav("Hello world")

    assert wav_bytes is not None
    assert wav_bytes.startswith(b"RIFF")
    assert b"WAVE" in wav_bytes


def test_iter_synthesize_wav_disabled(clean_tts):
    """Verify iter_synthesize_wav yields nothing when disabled."""
    clean_tts.enabled = False
    chunks = list(clean_tts.iter_synthesize_wav("Hello world"))
    assert len(chunks) == 0


def test_iter_synthesize_wav_empty(clean_tts):
    """Verify iter_synthesize_wav yields nothing for empty or whitespace text."""
    chunks = list(clean_tts.iter_synthesize_wav("   "))
    assert len(chunks) == 0


def test_iter_synthesize_wav_success(clean_tts):
    """Verify iter_synthesize_wav yields TTSChunkResult instances with sentence and wav_bytes."""
    clean_tts.pipeline = MagicMock()
    mock_chunk = MagicMock()
    mock_chunk.size = 50
    clean_tts.pipeline.return_value = [("Hello world.", "ps1", mock_chunk)]

    mock_pcm = MagicMock()
    mock_pcm.tobytes.return_value = b"\x00\x00" * 50
    mock_clipped = MagicMock()
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm
    mock_np.clip.return_value = mock_clipped

    chunks = list(clean_tts.iter_synthesize_wav("Hello world."))
    assert len(chunks) == 1
    result = chunks[0]
    from src.audio.tts_engine import TTSChunkResult
    assert isinstance(result, TTSChunkResult)
    assert result.sentence == "Hello world."
    assert result.wav_bytes.startswith(b"RIFF")
    assert b"WAVE" in result.wav_bytes

    # Backward compatibility: tuple unpacking and indexing
    sentence, wav_bytes = result
    assert sentence == "Hello world."
    assert wav_bytes == result.wav_bytes
    assert result[0] == "Hello world."
    assert result[1] == result.wav_bytes


def test_tts_chunk_result_dataclass():
    """Verify TTSChunkResult dataclass attributes, immutability, and tuple emulation."""
    from dataclasses import FrozenInstanceError

    from src.audio.tts_engine import TTSChunkResult

    chunk = TTSChunkResult(sentence="Sample sentence.", wav_bytes=b"RIFF_SAMPLE")
    assert chunk.sentence == "Sample sentence."
    assert chunk.wav_bytes == b"RIFF_SAMPLE"

    # Tuple unpacking
    s, b = chunk
    assert s == "Sample sentence."
    assert b == b"RIFF_SAMPLE"

    # Subscript indexing
    assert chunk[0] == "Sample sentence."
    assert chunk[1] == b"RIFF_SAMPLE"

    # Immutability
    with pytest.raises(FrozenInstanceError):
        chunk.sentence = "Mutated"  # type: ignore[misc]


def test_tts_cache_operations():
    """Verify _TTS_CACHE put, get, and key derivation."""
    from src.audio.tts_engine import (
        _TTS_CACHE,
        _tts_cache_get,
        _tts_cache_key,
        _tts_cache_put,
    )

    key = _tts_cache_key("test phrase")
    assert isinstance(key, str)
    assert len(key) == 64

    _tts_cache_put(key, b"wav_data")
    assert _tts_cache_get(key) == b"wav_data"
    assert key in _TTS_CACHE


def test_prewarm_tts_invokes_pipeline():
    """Verify prewarm_tts triggers _ensure_pipeline on the singleton."""
    from src.audio.tts_engine import prewarm_tts, tts

    with patch.object(tts, "_ensure_pipeline") as mock_ensure, patch.object(tts, "enabled", True):
        prewarm_tts()
        mock_ensure.assert_called_once()


def test_audio_package_exports():
    """Verify src.audio exports TTS contracts, singleton, and prewarming APIs."""
    import src.audio as audio_mod

    assert hasattr(audio_mod, "KokoroTTS")
    assert hasattr(audio_mod, "TTSChunkResult")
    assert hasattr(audio_mod, "tts")
    assert hasattr(audio_mod, "prewarm_tts")
    assert hasattr(audio_mod, "_TTS_CACHE")
    assert hasattr(audio_mod, "_tts_cache_get")
    assert hasattr(audio_mod, "_tts_cache_key")
    assert hasattr(audio_mod, "_tts_cache_put")
    assert hasattr(audio_mod, "LocalSTT")
    assert hasattr(audio_mod, "STTIPCMessage")


