# Citrine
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
    
    # Check that chunks were split and queued with generation tag
    assert clean_tts.text_queue.get_nowait() == (0, "Hello world")
    assert clean_tts.text_queue.get_nowait() == (0, "This is paragraph two.")
    assert clean_tts.text_queue.empty()


def test_flush_semantics(clean_tts):
    """Verify flush drains both text and audio queues and increments generation."""
    clean_tts.text_queue.put((0, "Chunk 1"))
    clean_tts.audio_queue.put((0, MagicMock()))

    assert not clean_tts.text_queue.empty()
    assert not clean_tts.audio_queue.empty()
    assert clean_tts._generation == 0

    clean_tts.flush()

    assert clean_tts.text_queue.empty()
    assert clean_tts.audio_queue.empty()
    assert clean_tts._generation == 1


def test_interrupt_semantics(clean_tts):
    """Verify interrupt sets flag, increments generation, flushes queues, and calls sounddevice stop."""
    clean_tts.text_queue.put((0, "Stale text"))
    clean_tts.audio_queue.put((0, MagicMock()))

    clean_tts.interrupt()

    assert clean_tts._interrupt_event.is_set()
    assert clean_tts._generation >= 1
    assert clean_tts.text_queue.empty()
    assert clean_tts.audio_queue.empty()
    assert mock_sd.stop.call_count >= 1


def test_shutdown_semantics(clean_tts):
    """Verify shutdown signals termination, flushes, and stops playback."""
    clean_tts.text_queue.put((0, "Stale text"))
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
    assert clean_tts.text_queue.get_nowait() == (0, "Already clean text")
    assert clean_tts.text_queue.get_nowait() == (0, "Paragraph two.")
    assert clean_tts.text_queue.empty()


def test_sequential_speak_preserves_generation(clean_tts):
    """Verify sequential speak() calls share the same generation and do not cut off queued audio."""
    clean_tts._ensure_initialized = MagicMock()

    clean_tts.speak_raw("Sentence one.")
    clean_tts.speak_raw("Sentence two.")

    # Both items must share generation 0
    assert clean_tts._generation == 0
    assert clean_tts.text_queue.get_nowait() == (0, "Sentence one.")
    assert clean_tts.text_queue.get_nowait() == (0, "Sentence two.")
    assert clean_tts.text_queue.empty()


def test_empty_sanitized_input_does_not_abort_active_speech(clean_tts):
    """Verify empty or emoji-only inputs do not bump generation or clear interrupt state."""
    clean_tts._ensure_initialized = MagicMock()

    clean_tts.speak_raw("Valid initial speech.")
    gen_before = clean_tts._generation

    # Speak whitespace and emoji-only strings
    clean_tts.speak("   ")
    clean_tts.speak("🎯💡")

    assert clean_tts._generation == gen_before
    # Only the initial valid speech was queued
    assert clean_tts.text_queue.get_nowait() == (gen_before, "Valid initial speech.")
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


def test_iter_synthesize_wav_lock_released_during_yield(clean_tts):
    """Verify self._inference_lock is released before each chunk is yielded to prevent HOL blocking."""
    clean_tts.pipeline = MagicMock()
    mock_chunk = MagicMock()
    mock_chunk.size = 50

    lock_states_during_inference = []

    def mock_pipeline_call(seg, **kwargs):
        lock_states_during_inference.append(clean_tts._inference_lock.locked())
        return [(seg, "ps", mock_chunk)]

    clean_tts.pipeline.side_effect = mock_pipeline_call

    mock_pcm = MagicMock()
    mock_pcm.tobytes.return_value = b"\x00\x00" * 50
    mock_clipped = MagicMock()
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm
    mock_np.clip.return_value = mock_clipped

    gen = clean_tts.iter_synthesize_wav("First sentence. Second sentence.")

    # Yield chunk 0
    chunk0 = next(gen)
    assert chunk0 is not None
    # Crucial assertion: Lock MUST be released while paused at yield boundary!
    assert clean_tts._inference_lock.locked() is False

    # Yield chunk 1
    chunk1 = next(gen)
    assert chunk1 is not None
    # Lock MUST be released again while paused
    assert clean_tts._inference_lock.locked() is False

    # Verify lock was held during both forward passes
    assert lock_states_during_inference == [True, True]


def test_progressive_split_first_chunk():
    """Verify progressive first-chunk splitting isolates an initial clause for long sentences."""
    # Short sentence remains intact
    short_sent = "The quick brown fox jumps over the lazy dog."
    c0, rem = KokoroTTS._progressive_split_first_chunk(short_sent)
    assert c0 == short_sent
    assert rem is None

    # Long sentence with clause connector gets progressively split
    long_sent = (
        "Performance optimization in modern neural text-to-speech architectures requires an "
        "end-to-end understanding of both software runtimes and numerical pipelines."
    )
    c0, rem = KokoroTTS._progressive_split_first_chunk(long_sent)
    assert c0 == "Performance optimization in modern neural text-to-speech architectures"
    assert rem == "requires an end-to-end understanding of both software runtimes and numerical pipelines."
    assert len(c0.split()) == 7
    assert len(c0) == 70

    # Long sentence with clause punctuation
    punct_sent = (
        "When building complex autonomous distributed systems, engineers must carefully balance asynchronous message passing."
    )
    c0_p, rem_p = KokoroTTS._progressive_split_first_chunk(punct_sent)
    assert c0_p == "When building complex autonomous distributed systems,"
    assert rem_p == "engineers must carefully balance asynchronous message passing."



def test_tts_chunk_result_dataclass():
    """Verify TTSChunkResult dataclass attributes and immutability."""
    from dataclasses import FrozenInstanceError

    from src.audio.tts_engine import TTSChunkResult

    chunk = TTSChunkResult(sentence="Sample sentence.", wav_bytes=b"RIFF_SAMPLE")
    assert chunk.sentence == "Sample sentence."
    assert chunk.wav_bytes == b"RIFF_SAMPLE"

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
    assert hasattr(audio_mod, "TTSEngine")
    assert hasattr(audio_mod, "TTSChunkResult")
    assert hasattr(audio_mod, "tts")
    assert hasattr(audio_mod, "prewarm_tts")
    assert hasattr(audio_mod, "_TTS_CACHE")
    assert hasattr(audio_mod, "_tts_cache_get")
    assert hasattr(audio_mod, "_tts_cache_key")
    assert hasattr(audio_mod, "_tts_cache_put")
    assert hasattr(audio_mod, "LocalSTT")
    assert hasattr(audio_mod, "STTIPCMessage")


def test_tts_provider_initialization_defaults(clean_tts):
    """Verify provider and API fields default to kokoro and tts-1."""
    assert clean_tts.provider == "kokoro"
    assert clean_tts.model == "tts-1"
    assert clean_tts.api_key is None
    assert clean_tts.api_base is None


def test_tts_provider_config_loading():
    """Verify provider-specific settings are loaded from config (keys come from .env)."""
    config_dict = {
        "tts.enabled": True,
        "tts.provider": "openai",
        "tts.model": "tts-1-hd",
        "tts.api_base": "https://api.openai.com/v1",
        "tts.voice": "nova",
        "tts.speed": 1.1,
    }
    with patch("src.core.config.get", side_effect=lambda k, d=None: config_dict.get(k, d)):
        engine = KokoroTTS()
        assert engine.provider == "openai"
        assert engine.model == "tts-1-hd"
        assert engine.api_base == "https://api.openai.com/v1"
        assert engine.voice == "nova"
        assert engine.speed == 1.1


def test_resolve_api_key_from_env(clean_tts, monkeypatch):
    """Verify API keys are resolved from environment variables (.env convention)."""
    clean_tts.provider = "openrouter"
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-from-env")
    assert clean_tts._resolve_api_key() == "sk-or-from-env"

    clean_tts.provider = "openai"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-from-env")
    assert clean_tts._resolve_api_key() == "sk-openai-from-env"

    clean_tts.provider = "elevenlabs"
    monkeypatch.setenv("ELEVENLABS_API_KEY", "eleven-from-env")
    assert clean_tts._resolve_api_key() == "eleven-from-env"


def test_resolve_voice_and_model(clean_tts):
    """Verify default voice and model mapping logic for cloud providers."""
    # Default af_heart voice maps to alloy for OpenAI and OpenRouter
    clean_tts.provider = "openai"
    clean_tts.voice = "af_heart"
    assert clean_tts._resolve_voice() == "alloy"

    clean_tts.provider = "openrouter"
    assert clean_tts._resolve_voice() == "alloy"

    clean_tts.voice = "nova"
    assert clean_tts._resolve_voice() == "nova"

    # Model resolution
    clean_tts.provider = "openai"
    clean_tts.model = "tts-1"
    assert clean_tts._resolve_model() == "tts-1"

    clean_tts.provider = "openrouter"
    clean_tts.model = "tts-1"
    assert clean_tts._resolve_model() == "openai/tts-1"

    clean_tts.model = "openai/tts-1-hd"
    assert clean_tts._resolve_model() == "openai/tts-1-hd"

    clean_tts.provider = "elevenlabs"
    clean_tts.model = "eleven_multilingual_v2"
    assert clean_tts._resolve_model() == "elevenlabs/eleven_multilingual_v2"


def test_synthesize_api_openrouter(clean_tts, monkeypatch):
    """Verify OpenRouter uses default base URL and OPENROUTER_API_KEY."""
    clean_tts.provider = "openrouter"
    clean_tts.model = "openai/tts-1"
    clean_tts.voice = "alloy"
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-testkey")

    dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    mock_resp = MagicMock()
    mock_resp.content = dummy_wav

    with patch("litellm.speech", return_value=mock_resp) as mock_speech:
        result = clean_tts._synthesize_api("Hello from OpenRouter TTS!")
        assert result == dummy_wav
        mock_speech.assert_called_once_with(
            model="openai/tts-1",
            input="Hello from OpenRouter TTS!",
            voice="alloy",
            response_format="wav",
            api_key="sk-or-v1-testkey",
            api_base="https://openrouter.ai/api/v1",
            speed=1.2,
        )


def test_synthesize_api_litellm_mock(clean_tts):
    """Verify _synthesize_api invokes litellm.speech with correct parameters."""
    clean_tts.provider = "openai"
    clean_tts.model = "tts-1"
    clean_tts.voice = "nova"
    clean_tts.api_key = "sk-test-key"

    dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    mock_resp = MagicMock()
    mock_resp.content = dummy_wav

    with patch("litellm.speech", return_value=mock_resp) as mock_speech:
        result = clean_tts._synthesize_api("Hello from Citrine!")
        assert result == dummy_wav
        mock_speech.assert_called_once_with(
            model="tts-1",
            input="Hello from Citrine!",
            voice="nova",
            response_format="wav",
            api_key="sk-test-key",
            speed=1.2,
        )


def test_synthesize_wav_api_provider(clean_tts):
    """Verify synthesize_wav delegates to _synthesize_api when provider is not kokoro."""
    clean_tts.provider = "openai"
    dummy_wav = b"RIFF_API_WAV"

    with patch.object(clean_tts, "_synthesize_api", return_value=dummy_wav) as mock_api:
        wav = clean_tts.synthesize_wav("Testing speech output.")
        assert wav == dummy_wav
        mock_api.assert_called_once_with("Testing speech output.")


def test_iter_synthesize_wav_api_provider(clean_tts):
    """Verify iter_synthesize_wav splits sentences and yields TTSChunkResult per sentence."""
    clean_tts.provider = "elevenlabs"
    dummy_wav = b"RIFF_API_STREAM"

    with patch.object(clean_tts, "_synthesize_api", return_value=dummy_wav) as mock_api:
        chunks = list(clean_tts.iter_synthesize_wav("First sentence. Second sentence."))
        assert len(chunks) == 2
        assert chunks[0].sentence == "First sentence."
        assert chunks[0].wav_bytes == dummy_wav
        assert chunks[1].sentence == "Second sentence."
        assert chunks[1].wav_bytes == dummy_wav
        assert mock_api.call_count == 2


def test_playback_worker_tuple_samplerate(clean_tts):
    """Verify _playback_worker handles (audio_data, sr) tuple gracefully."""
    mock_sd.reset_mock()
    clean_tts._stop_event.clear()
    clean_tts._interrupt_event.clear()

    dummy_data = MagicMock()
    clean_tts.audio_queue.put((dummy_data, 44100))

    # Stop after one iteration
    def stop_after_play(*args, **kwargs):
        clean_tts._stop_event.set()

    mock_sd.play.side_effect = stop_after_play
    mock_sd.get_stream.return_value = None

    clean_tts._playback_worker()

    mock_sd.play.assert_called_once_with(dummy_data, samplerate=44100)


def test_float_to_wav_bytes():
    """Verify _float_to_wav_bytes packs samples into standard RIFF WAV format."""
    from src.audio.tts_engine import _float_to_wav_bytes

    mock_clipped = MagicMock()
    mock_pcm16 = MagicMock()
    mock_pcm16.tobytes.return_value = b"\x00\x00\x01\x00"
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm16
    mock_np.clip.return_value = mock_clipped

    wav_bytes = _float_to_wav_bytes(mock_clipped, samplerate=24000)
    assert wav_bytes.startswith(b"RIFF")
    assert b"WAVE" in wav_bytes


def test_chunk_to_wav_empty(clean_tts):
    """Verify _chunk_to_wav returns None when the chunk has size 0."""
    empty_chunk = MagicMock(spec=["size"])
    empty_chunk.size = 0
    assert clean_tts._chunk_to_wav(empty_chunk) is None


def test_chunk_to_wav_delegation(clean_tts):
    """Verify _chunk_to_wav delegates to _float_to_wav_bytes for non-empty audio."""
    dummy_chunk = MagicMock()
    dummy_chunk.size = 100
    with patch("src.audio.tts_engine._float_to_wav_bytes", return_value=b"RIFF_MOCK_WAV") as mock_encode:
        res = clean_tts._chunk_to_wav(dummy_chunk)
        assert res == b"RIFF_MOCK_WAV"
        mock_encode.assert_called_once()


def test_audio_array_to_wav_delegation(clean_tts):
    """Verify _audio_array_to_wav delegates to _float_to_wav_bytes."""
    dummy_data = MagicMock()
    with patch("src.audio.tts_engine._float_to_wav_bytes", return_value=b"RIFF_DELEGATED_WAV") as mock_encode:
        res = clean_tts._audio_array_to_wav(dummy_data, 22050)
        assert res == b"RIFF_DELEGATED_WAV"
        mock_encode.assert_called_once_with(dummy_data, 22050)


def test_float_to_wav_bytes_multichannel():
    """Verify _float_to_wav_bytes supports multi-channel audio."""
    from src.audio.tts_engine import _float_to_wav_bytes

    mock_arr = MagicMock()
    mock_arr.ndim = 2
    mock_arr.shape = (100, 2)
    mock_clipped = MagicMock()
    mock_pcm16 = MagicMock()
    mock_pcm16.tobytes.return_value = b"\x00\x00\x01\x00" * 2
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm16
    mock_clipped.ndim = 2
    mock_clipped.shape = (100, 2)
    mock_np.clip.return_value = mock_clipped

    wav_bytes = _float_to_wav_bytes(mock_arr, samplerate=48000)
    assert wav_bytes.startswith(b"RIFF")
    assert b"WAVE" in wav_bytes


def test_detect_optimal_torch_threads(clean_tts):
    """Verify _detect_optimal_torch_threads detects and bounds thread count."""
    with patch("os.process_cpu_count", return_value=16):
        assert clean_tts._detect_optimal_torch_threads() == 8

    with patch("os.process_cpu_count", return_value=1):
        assert clean_tts._detect_optimal_torch_threads() == 2

    with patch("os.process_cpu_count", return_value=6):
        assert clean_tts._detect_optimal_torch_threads() == 6


def test_load_tts_config_auto_threads(clean_tts):
    """Verify _load_tts_config resolves 'auto' or '0' to optimal threads."""
    with patch("src.core.config.get", side_effect=lambda k, d: "auto" if k == "tts.torch_threads" else d), \
         patch.object(clean_tts, "_detect_optimal_torch_threads", return_value=8):
        clean_tts._load_tts_config()
        assert clean_tts.torch_threads == 8


def test_resolve_voice_pack_caching_and_blending(clean_tts):
    """Verify _resolve_voice_pack handles blending syntax and caches results."""
    mock_pipeline = MagicMock()
    mock_pipeline.voices = {}
    mock_pack1 = MagicMock()
    mock_pack1.to.return_value = mock_pack1
    mock_pack2 = MagicMock()
    mock_pack2.to.return_value = mock_pack2

    def load_single_mock(v):
        if v == "af_heart":
            return mock_pack1
        if v == "af_nicole":
            return mock_pack2
        return MagicMock()

    mock_pipeline.load_single_voice.side_effect = load_single_mock
    clean_tts.pipeline = mock_pipeline

    # Test single voice
    res1 = clean_tts._resolve_voice_pack("af_heart")
    assert res1 == mock_pack1
    assert "af_heart" in clean_tts._voice_cache

    # Subsequent call hits cache without calling pipeline
    mock_pipeline.load_single_voice.reset_mock()
    res1_cached = clean_tts._resolve_voice_pack("af_heart")
    assert res1_cached == mock_pack1
    mock_pipeline.load_single_voice.assert_not_called()

    # Test weighted blend
    blend_res = clean_tts._resolve_voice_pack("af_heart(1)+af_nicole(3)")
    assert "af_heart(1)+af_nicole(3)" in clean_tts._voice_cache
    assert blend_res is not None


def test_tts_inference_lock_present(clean_tts):
    """Verify _inference_lock is initialized and can be acquired."""
    import threading
    assert hasattr(clean_tts, "_inference_lock")
    assert isinstance(clean_tts._inference_lock, type(threading.Lock()))


def test_resolve_voice_pack_reentrant_lock(clean_tts):
    """Verify _resolve_voice_pack does not deadlock when pipeline is None."""
    import threading

    clean_tts.pipeline = None
    clean_tts._ensure_pipeline = MagicMock(return_value=False)

    # Calling _resolve_voice_pack must acquire self._lock and invoke _ensure_pipeline
    # without deadlocking on reentrant acquisition
    res = clean_tts._resolve_voice_pack("af_heart")
    assert res is None
    clean_tts._ensure_pipeline.assert_called_once()
    assert isinstance(clean_tts._lock, type(threading.RLock()))


def test_tts_cache_key_differentiation():
    """Verify _tts_cache_key produces distinct hashes when configuration changes."""
    from src.audio.tts_engine import _tts_cache_key

    text = "Identical spoken response text."
    k1 = _tts_cache_key(text, voice="af_heart", speed=1.0, provider="kokoro", model="tts-1")
    k2 = _tts_cache_key(text, voice="af_nicole", speed=1.0, provider="kokoro", model="tts-1")
    k3 = _tts_cache_key(text, voice="af_heart", speed=1.2, provider="kokoro", model="tts-1")
    k4 = _tts_cache_key(text, voice="af_heart", speed=1.0, provider="openai", model="tts-1")
    k5 = _tts_cache_key(text, voice="af_heart", speed=1.0, provider="kokoro", model="tts-1-hd")

    assert len({k1, k2, k3, k4, k5}) == 5


def test_float_to_wav_bytes_planar_multichannel():
    """Verify _float_to_wav_bytes detects planar (channels, samples) and transposes."""
    from src.audio.tts_engine import _float_to_wav_bytes

    mock_arr = MagicMock()
    mock_arr.ndim = 2
    mock_arr.shape = (2, 500)  # Planar stereo (C=2, N=500)
    mock_arr.__array__ = MagicMock()
    mock_clipped = MagicMock()
    mock_pcm16 = MagicMock()
    mock_pcm16.ndim = 2
    mock_pcm16.shape = (2, 500)
    mock_pcm16.T = MagicMock()
    mock_pcm16.T.shape = (500, 2)
    mock_pcm16.tobytes.return_value = b"\x00\x00\x01\x00" * 500
    mock_clipped.__mul__.return_value.astype.return_value = mock_pcm16
    mock_np.clip.return_value = mock_clipped
    mock_np.ascontiguousarray.return_value = mock_pcm16

    wav_bytes = _float_to_wav_bytes(mock_arr, samplerate=24000)
    assert wav_bytes.startswith(b"RIFF")
    assert b"WAVE" in wav_bytes
    mock_np.ascontiguousarray.assert_called_once()






