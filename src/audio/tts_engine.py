# Citrine v0.6.1
# src/audio/tts_engine.py
# Purpose: Handles text-to-speech using Kokoro, with lazy initialization,
#          interrupt/flush support, incremental audio streaming, and robust
#          lifecycle management.

import hashlib
import logging
import queue
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("citrine.tts")

# Type hints for lazy-loaded globals
torch: Any = None
sd: Any = None
KPipeline: Any = None


@dataclass(frozen=True, slots=True)
class TTSChunkResult:
    """Single synthesized audio chunk yielded by KokoroTTS.iter_synthesize_wav."""

    sentence: str
    wav_bytes: bytes

    def __iter__(self) -> Iterator[Any]:
        """Allow tuple unpacking: `sentence, wav_bytes = chunk`."""
        return iter((self.sentence, self.wav_bytes))

    def __getitem__(self, index: int) -> Any:
        """Allow indexing for tuple backward compatibility."""
        return (self.sentence, self.wav_bytes)[index]


class KokoroTTS:
    """Kokoro TTS engine with background generation and playback threads.

    Architecture:
        speak() → text_queue → [Worker Thread: KPipeline] → audio_queue → [Player Thread: sounddevice]

    Thread safety:
        - speak(), flush(), interrupt(), shutdown() are safe to call from any thread.
        - _process_queue() and _playback_worker() run on dedicated daemon threads.
        - _ensure_initialized() uses a lock to prevent race conditions on startup.
    """

    DEFAULT_STREAM_SPLIT_PATTERN = r"(?<=[.!?;:])\s+|\n+"

    def __init__(self, voice: str | None = None) -> None:
        self.voice: str = voice or "af_heart"
        self.speed: float = 1.2
        self.device: str = "cpu"
        self.lang_code: str = "a"
        self.torch_threads: int = 4
        self.samplerate: int = 24000
        self.split_pattern: str = r"\n+"
        self.enabled: bool = True
        self._load_tts_config()

        self.text_queue: queue.Queue[str] = queue.Queue()
        self.audio_queue: queue.Queue[Any] = queue.Queue()
        self._stop_event = threading.Event()
        self._interrupt_event = threading.Event()

        self.pipeline: Any = None
        self.worker: threading.Thread | None = None
        self.player_thread: threading.Thread | None = None
        self._initialized: bool = False
        self._lock = threading.Lock()

    def _load_tts_config(self) -> None:
        """Load TTS settings from Citrine's config.yaml."""
        try:
            from src.core import config as citrine_config

            self.enabled = bool(citrine_config.get("tts.enabled", True))
            self.voice = str(citrine_config.get("tts.voice", self.voice))
            self.speed = float(citrine_config.get("tts.speed", self.speed))
            self.device = str(citrine_config.get("tts.device", self.device))
            self.lang_code = str(citrine_config.get("tts.lang_code", self.lang_code))
            self.torch_threads = int(citrine_config.get("tts.torch_threads", self.torch_threads))
            self.samplerate = int(citrine_config.get("tts.samplerate", self.samplerate))
            self.split_pattern = str(citrine_config.get("tts.split_pattern", self.split_pattern))
        except Exception as e:
            logger.warning(f"Could not load TTS config: {e}")

    def _ensure_initialized(self) -> None:
        """Lazily start worker and player threads on first speak() call."""
        with self._lock:
            if self._initialized:
                return

            # Probe for required voice packages before spawning threads.
            # If the [voice] extras group isn't installed, disable TTS gracefully.
            try:
                import importlib
                for pkg in ("torch", "kokoro", "sounddevice"):
                    importlib.import_module(pkg)
            except ImportError as e:
                logger.info(
                    f"TTS disabled: missing package '{e.name}'. "
                    "Install with: pip install -e '.[voice]'"
                )
                self.enabled = False
                self._initialized = True
                return

            self.worker = threading.Thread(
                target=self._process_queue, daemon=True, name="TTS_Worker"
            )
            self.worker.start()

            self.player_thread = threading.Thread(
                target=self._playback_worker, daemon=True, name="TTS_Player"
            )
            self.player_thread.start()

            self._initialized = True

    def speak(self, text: str) -> None:
        """Push text to the TTS pipeline for synthesis and playback.

        Text is sanitized through tts_parser.sanitize_text() before being
        split on newlines and queued for the background worker.
        """
        if not self.enabled or not text.strip():
            return

        self._ensure_initialized()

        # Clear any previous interrupt so new speech can flow
        self._interrupt_event.clear()

        # Run through the unified text normalization pipeline
        from src.audio.tts_parser import sanitize_text
        safe_text = sanitize_text(text)

        if not safe_text.strip():
            return

        # Split on paragraph boundaries and queue each chunk
        for chunk in re.split(r"\n\n+", safe_text):
            chunk = chunk.strip()
            if chunk:
                self.text_queue.put(chunk)

    def speak_raw(self, text: str) -> None:
        """Push pre-sanitized text directly to the TTS pipeline.

        Use this when the caller has already run sanitize_text() and wants to
        avoid the double-sanitization overhead. speak() calls sanitize_text()
        internally; speak_raw() skips that step entirely.

        The safe entry point for raw LLM text (e.g., main.py's action_read_last
        and the murmur mixin) remains speak().
        """
        if not self.enabled or not text.strip():
            return

        self._ensure_initialized()

        # Clear any previous interrupt so new speech can flow
        self._interrupt_event.clear()

        # Split on paragraph boundaries and queue each chunk
        for chunk in re.split(r"\n\n+", text):
            chunk = chunk.strip()
            if chunk:
                self.text_queue.put(chunk)

    def flush(self) -> None:
        """Clear all pending text and audio without stopping the threads.

        Use this when the user starts a new turn and old speech is no longer relevant.
        """
        self._drain_queue(self.text_queue)
        self._drain_queue(self.audio_queue)

    def interrupt(self) -> None:
        """Immediately stop current playback and clear all pending speech.

        Use this when the user presses Escape/abort.
        """
        self._interrupt_event.set()
        self.flush()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass

    def _ensure_pipeline(self) -> bool:
        """Lazily initialize KPipeline if not already initialized."""
        if self.pipeline is not None:
            return True

        with self._lock:
            if self.pipeline is not None:
                return True

            try:
                global torch, KPipeline
                import torch
                from kokoro import KPipeline

                torch.set_num_threads(self.torch_threads)
                self.pipeline = KPipeline(lang_code=self.lang_code, device=self.device)
                logger.info(
                    f"Kokoro pipeline initialized: voice={self.voice}, device={self.device}, "
                    f"lang_code={self.lang_code}, speed={self.speed}"
                )
                return True
            except Exception as e:
                logger.warning(f"Could not initialize Kokoro pipeline: {e}")
                return False

    def _chunk_to_wav(self, chunk: Any) -> bytes | None:
        """Convert a single float32 audio chunk from KPipeline to 16-bit PCM WAV bytes."""
        try:
            import io
            import wave

            import numpy as np

            if hasattr(chunk, "cpu"):
                chunk = chunk.cpu().numpy()
            elif not isinstance(chunk, np.ndarray):
                chunk = np.array(chunk, dtype=np.float32)

            if chunk.size == 0:
                return None

            clipped = np.clip(chunk, -1.0, 1.0)
            pcm_16 = (clipped * 32767).astype(np.int16)

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit PCM = 2 bytes
                wav_file.setframerate(self.samplerate)
                raw_bytes = pcm_16.tobytes() if hasattr(pcm_16, "tobytes") else bytes(pcm_16)
                wav_file.writeframes(raw_bytes)

            return buf.getvalue()
        except Exception as e:
            logger.error(f"_chunk_to_wav failed: {e}", exc_info=True)
            return None

    def iter_synthesize_wav(
        self, text: str, split_pattern: str | None = None
    ) -> Iterator[TTSChunkResult]:
        """Yields TTSChunkResult for each synthesized audio chunk as it becomes available.

        Uses sentence-level splitting to yield the first chunk within ~350-500ms on CPU,
        allowing consumer clients to stream audio without waiting for the entire text.
        """
        if not self.enabled or not text or not text.strip():
            return

        from src.audio.tts_parser import sanitize_text
        clean_text = sanitize_text(text)
        if not clean_text.strip():
            return

        if not self._ensure_pipeline():
            return

        pattern = split_pattern or self.DEFAULT_STREAM_SPLIT_PATTERN

        try:
            generator = self.pipeline(
                clean_text,
                voice=self.voice,
                speed=self.speed,
                split_pattern=pattern,
            )

            for gs, _ps, chunk in generator:
                if chunk is not None:
                    wav_bytes = self._chunk_to_wav(chunk)
                    if wav_bytes:
                        yield TTSChunkResult(sentence=str(gs).strip(), wav_bytes=wav_bytes)
        except Exception as e:
            logger.error(f"iter_synthesize_wav failed: {e}", exc_info=True)

    def synthesize_wav(self, text: str) -> bytes | None:
        """Synthesize speech audio for the provided text and return WAV bytes in memory.

        Converts float32 audio chunks generated by KPipeline to 16-bit PCM WAV.
        Does not queue to sounddevice or background playback threads.
        """
        if not self.enabled or not text or not text.strip():
            return None

        from src.audio.tts_parser import sanitize_text
        clean_text = sanitize_text(text)
        if not clean_text.strip():
            return None

        if not self._ensure_pipeline():
            return None

        try:
            import io
            import wave

            import numpy as np

            generator = self.pipeline(
                clean_text,
                voice=self.voice,
                speed=self.speed,
                split_pattern=self.split_pattern,
            )

            audio_chunks = []
            for _gs, _ps, chunk in generator:
                if chunk is not None:
                    if hasattr(chunk, "cpu"):
                        chunk = chunk.cpu().numpy()
                    audio_chunks.append(chunk)

            if not audio_chunks:
                return None

            full_audio = np.concatenate(audio_chunks)
            if full_audio.size == 0:
                return None

            # Clip float32 to [-1.0, 1.0] and scale to 16-bit PCM
            clipped = np.clip(full_audio, -1.0, 1.0)
            pcm_16 = (clipped * 32767).astype(np.int16)

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit PCM = 2 bytes
                wav_file.setframerate(self.samplerate)
                raw_bytes = pcm_16.tobytes() if hasattr(pcm_16, "tobytes") else bytes(pcm_16)
                wav_file.writeframes(raw_bytes)

            return buf.getvalue()
        except Exception as e:
            logger.error(f"synthesize_wav failed: {e}", exc_info=True)
            return None

    def _process_queue(self) -> None:
        """Worker thread: consume text, generate audio via KPipeline, queue for playback."""
        # Import heavy libraries here in the background thread to avoid blocking the UI
        global torch, sd, KPipeline
        import sounddevice as sd
        import torch
        from kokoro import KPipeline

        self._ensure_pipeline()

        while not self._stop_event.is_set():
            try:
                text = self.text_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            # Skip if interrupted while waiting
            if self._interrupt_event.is_set():
                continue

            try:
                if self.pipeline is None:
                    continue

                generator = self.pipeline(
                    text,
                    voice=self.voice,
                    speed=self.speed,
                    split_pattern=self.split_pattern,
                )

                # Stream audio chunks incrementally instead of concatenating everything.
                # This reduces time-to-first-audio for long paragraphs.
                for _gs, _ps, audio in generator:
                    if self._interrupt_event.is_set():
                        break
                    if audio is not None:
                        self.audio_queue.put(audio)

            except Exception as e:
                logger.error(f"TTS generation failed: {e}")

    def _playback_worker(self) -> None:
        """Player thread: dequeue and play audio chunks sequentially."""
        import sounddevice as sd

        while not self._stop_event.is_set():
            try:
                audio = self.audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            # Skip playback if interrupted
            if self._interrupt_event.is_set():
                continue

            try:
                sd.play(audio, samplerate=self.samplerate)
                # Poll for completion so we can respond to interrupts quickly
                stream = sd.get_stream()
                while stream is not None and stream.active:
                    if self._interrupt_event.is_set():
                        sd.stop()
                        break
                    self._stop_event.wait(timeout=0.05)
                    stream = sd.get_stream()
            except Exception as e:
                # sounddevice may raise if no output device is available
                logger.debug(f"TTS playback issue: {e}")

    def shutdown(self) -> None:
        """Cleanly terminate the TTS worker threads and stop all playback."""
        self._stop_event.set()
        self.flush()

        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=2.0)
        if self.player_thread and self.player_thread.is_alive():
            self.player_thread.join(timeout=2.0)

        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass

    @staticmethod
    def _drain_queue(q: queue.Queue) -> None:
        """Empty a queue without blocking."""
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                break


# Global Singleton
tts = KokoroTTS()

# ── TTS synthesis cache ──────────────────────────────────────────────────
# LRU-style dict keyed on SHA-256 of the input text.
# Avoids re-synthesizing the same response when the user clicks "Read" again.
_TTS_CACHE: dict[str, bytes] = {}
_TTS_CACHE_MAX = 32
_tts_cache_lock = threading.Lock()


def _tts_cache_key(text: str) -> str:
    """Derive SHA-256 cache key for input text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tts_cache_get(key: str) -> bytes | None:
    """Retrieve cached WAV bytes by key."""
    with _tts_cache_lock:
        return _TTS_CACHE.get(key)


def _tts_cache_put(key: str, wav: bytes) -> None:
    """Store WAV bytes in the LRU cache."""
    with _tts_cache_lock:
        if len(_TTS_CACHE) >= _TTS_CACHE_MAX:
            oldest = next(iter(_TTS_CACHE))
            del _TTS_CACHE[oldest]
        _TTS_CACHE[key] = wav


def prewarm_tts() -> None:
    """Load the Kokoro pipeline in a background thread so the first
    TTS request doesn't pay the cold-start penalty."""
    try:
        if tts.enabled:
            tts._ensure_pipeline()
            logger.info("TTS pipeline pre-warmed")
    except Exception as e:
        logger.debug("TTS pre-warm skipped: %s", e)


_prewarm_tts = prewarm_tts

__all__ = [
    "_TTS_CACHE",
    "KokoroTTS",
    "TTSChunkResult",
    "_prewarm_tts",
    "_tts_cache_get",
    "_tts_cache_key",
    "_tts_cache_put",
    "prewarm_tts",
    "tts",
]
