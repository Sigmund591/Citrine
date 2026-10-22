# Citrine
# src/audio/tts_engine.py
# Purpose: Single source of truth for text-to-speech synthesis caching, pipeline prewarming,
#          and PCM WAV encoding. Owns `_TTS_CACHE`, `_tts_cache_key`, `_float_to_wav_bytes()`,
#          and `prewarm_tts()` across runtimes; defines canonical streaming contracts
#          (`TTSStreamChunk`, `TTSChunkResult`).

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


def _float_to_wav_bytes(arr: Any, samplerate: int) -> bytes:
    """Encode float audio samples into 16-bit mono or multi-channel PCM WAV bytes.

    Uses direct binary RIFF/WAVE header packing to minimize intermediate
    memory allocations and avoid wave.open / io.BytesIO overhead. Enforces
    little-endian 16-bit PCM for RIFF compliance across all CPU architectures.

    Args:
        arr: 1D or 2D array-like with audio samples in [-1.0, 1.0].
        samplerate: Audio sample rate in Hz.

    Returns:
        Encoded WAV file bytes.
    """
    import struct

    import numpy as np

    arr_np = np.asarray(arr) if not hasattr(arr, "ndim") else arr
    clipped = np.clip(arr_np, -1.0, 1.0)
    pcm_16 = (clipped * 32767).astype("<i2")

    ndim = getattr(pcm_16, "ndim", None)
    if isinstance(ndim, int) and ndim == 2:
        shape = getattr(pcm_16, "shape", ())
        if len(shape) == 2:
            # Check for planar (channels, samples) where channels <= 8 vs interleaved (samples, channels)
            if shape[0] <= 8 and shape[0] < shape[1]:
                channels = shape[0]
                pcm_16 = np.ascontiguousarray(pcm_16.T)
            else:
                channels = shape[1]
        else:
            channels = 1
    else:
        channels = 1

    raw_bytes = pcm_16.tobytes() if hasattr(pcm_16, "tobytes") else bytes(pcm_16)
    data_size = len(raw_bytes)
    block_align = channels * 2
    byte_rate = samplerate * block_align

    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        data_size + 36,
        b"WAVE",
        b"fmt ",
        16,          # Subchunk1Size (16 for PCM)
        1,           # AudioFormat (1 for PCM)
        channels,
        samplerate,
        byte_rate,
        block_align,
        16,          # BitsPerSample
        b"data",
        data_size,
    )
    return header + raw_bytes


class KokoroTTS:
    """Kokoro and Cloud API TTS engine with background generation and playback threads.

    Architecture:
        speak() → text_queue → [Worker Thread: KPipeline or API] → audio_queue → [Player Thread: sounddevice]

    Thread safety:
        - speak(), flush(), interrupt(), shutdown() are safe to call from any thread.
        - _process_queue() and _playback_worker() run on dedicated daemon threads.
        - _ensure_initialized() uses a lock to prevent race conditions on startup.
        - _inference_lock coordinates PyTorch inference across concurrent web requests.
    """

    DEFAULT_STREAM_SPLIT_PATTERN = r"(?<=[.!?;:])\s+|\n+"

    def __init__(self, voice: str | None = None) -> None:
        self.provider: str = "kokoro"
        self.model: str = "tts-1"
        self.api_key: str | None = None
        self.api_base: str | None = None
        self.voice: str = voice or "af_heart"
        self.speed: float = 1.2
        self.device: str = "cpu"
        self.lang_code: str = "a"
        self.torch_threads: int = 4
        self.samplerate: int = 24000
        self.split_pattern: str = self.DEFAULT_STREAM_SPLIT_PATTERN
        self.enabled: bool = True
        self._load_tts_config()

        self.text_queue: queue.Queue[tuple[int, str]] = queue.Queue()
        self.audio_queue: queue.Queue[Any] = queue.Queue()
        self._stop_event = threading.Event()
        self._interrupt_event = threading.Event()

        self.pipeline: Any = None
        self._voice_cache: dict[str, Any] = {}
        self.worker: threading.Thread | None = None
        self.player_thread: threading.Thread | None = None
        self._initialized: bool = False
        self._lock = threading.RLock()
        self._inference_lock = threading.Lock()
        self._generation: int = 0

    @staticmethod
    def _detect_optimal_torch_threads() -> int:
        """Detect optimal CPU thread count for neural inference based on physical cores."""
        try:
            import os

            cores = getattr(os, "process_cpu_count", os.cpu_count)()
            if cores and cores > 0:
                return min(8, max(2, cores))
        except Exception:
            pass
        return 4

    def _load_tts_config(self) -> None:
        """Load TTS settings from Citrine's config.yaml."""
        try:
            from src.core import config as citrine_config

            self.enabled = bool(citrine_config.get("tts.enabled", True))
            self.provider = str(citrine_config.get("tts.provider", self.provider)).lower().strip()
            self.model = str(citrine_config.get("tts.model", self.model))
            self.api_base = citrine_config.get("tts.api_base", self.api_base)
            self.voice = str(citrine_config.get("tts.voice", self.voice))
            self.speed = float(citrine_config.get("tts.speed", self.speed))
            self.device = str(citrine_config.get("tts.device", self.device))
            self.lang_code = str(citrine_config.get("tts.lang_code", self.lang_code))

            raw_threads = citrine_config.get("tts.torch_threads", self.torch_threads)
            if raw_threads in ("auto", "0", 0, None):
                self.torch_threads = self._detect_optimal_torch_threads()
            else:
                self.torch_threads = int(raw_threads)

            self.samplerate = int(citrine_config.get("tts.samplerate", self.samplerate))
            raw_pattern = citrine_config.get("tts.split_pattern")
            if raw_pattern and str(raw_pattern).strip() not in (r"\n+", "\\n+"):
                self.split_pattern = str(raw_pattern)
            else:
                self.split_pattern = self.DEFAULT_STREAM_SPLIT_PATTERN
        except Exception as e:
            logger.warning(f"Could not load TTS config: {e}")

    def _ensure_initialized(self) -> None:
        """Lazily start worker and player threads on first speak() call."""
        with self._lock:
            if self._initialized:
                return

            # Probe for required voice packages before spawning threads.
            if self.provider == "kokoro":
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
            else:
                try:
                    import importlib
                    importlib.import_module("sounddevice")
                except ImportError as e:
                    logger.info(
                        f"TTS local playback unavailable: missing package '{e.name}'."
                    )

            self.worker = threading.Thread(
                target=self._process_queue, daemon=True, name="TTS_Worker"
            )
            self.worker.start()

            self.player_thread = threading.Thread(
                target=self._playback_worker, daemon=True, name="TTS_Player"
            )
            self.player_thread.start()

            self._initialized = True

    def _resolve_voice(self) -> str:
        """Resolve voice target based on provider defaults if voice is untouched."""
        if self.provider in ("openai", "openrouter") and (self.voice.startswith("af_") or self.voice.startswith("am_")):
            return "alloy"
        return self.voice

    def _resolve_api_key(self) -> str | None:
        """Resolve API key from .env / environment variables, matching backend conventions."""
        if self.api_key:
            return self.api_key

        import os

        if (
            not os.environ.get("OPENROUTER_API_KEY")
            and not os.environ.get("OPENAI_API_KEY")
            and not os.environ.get("ELEVENLABS_API_KEY")
        ):
            try:
                from dotenv import load_dotenv
                load_dotenv()
            except ImportError:
                pass

        if self.provider == "openrouter":
            return os.getenv("OPENROUTER_API_KEY") or os.getenv("TTS_API_KEY")
        if self.provider == "openai":
            return os.getenv("OPENAI_API_KEY") or os.getenv("TTS_API_KEY")
        if self.provider == "elevenlabs":
            return os.getenv("ELEVENLABS_API_KEY") or os.getenv("TTS_API_KEY")
        return os.getenv("TTS_API_KEY")

    def _resolve_api_base(self) -> str | None:
        """Resolve API base URL for custom OpenAI-compatible endpoints or OpenRouter."""
        if self.api_base:
            return self.api_base
        import os

        if self.provider == "openrouter":
            return os.getenv("OPENROUTER_API_BASE") or "https://openrouter.ai/api/v1"
        return os.getenv("OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL") or os.getenv("TTS_API_BASE")

    def _resolve_model(self) -> str:
        """Resolve canonical LiteLLM model identifier for TTS."""
        model = self.model
        if self.provider == "openrouter":
            if "/" not in model:
                return f"openai/{model}"
            return model
        if self.provider == "openai":
            if not model.startswith(("openai/", "tts-")):
                return f"openai/{model}"
            return model
        if self.provider == "elevenlabs":
            if not model.startswith("elevenlabs/"):
                return f"elevenlabs/{model}"
            return model
        if "/" not in model and self.provider != "kokoro":
            return f"{self.provider}/{model}"
        return model

    def _wav_to_audio_array(self, wav_bytes: bytes) -> tuple[Any, int] | None:
        """Decode audio bytes (WAV, MP3, etc.) into a float32 numpy array and sample rate."""
        try:
            import io

            import soundfile as sf
            data, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
            return data, sr
        except Exception:
            pass

        try:
            import io
            import wave

            import numpy as np
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                sr = wf.getframerate()
                sampwidth = wf.getsampwidth()
                frames = wf.readframes(wf.getnframes())
                if sampwidth == 2:
                    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32767.0
                    return data, sr
                if sampwidth == 4:
                    data = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483647.0
                    return data, sr
        except Exception as e:
            logger.debug(f"Failed to decode WAV frames: {e}")
        return None

    def _audio_array_to_wav(self, data: Any, samplerate: int) -> bytes | None:
        """Convert numpy audio array to 16-bit PCM WAV bytes."""
        try:
            return _float_to_wav_bytes(data, samplerate)
        except Exception as e:
            logger.debug(f"_audio_array_to_wav failed: {e}")
            return None

    def _synthesize_api(self, text: str) -> bytes | None:
        """Synthesize text via LiteLLM speech API and return 16-bit PCM WAV bytes."""
        if not text or not text.strip():
            return None

        try:
            import litellm

            model = self._resolve_model()
            voice = self._resolve_voice()
            api_key = self._resolve_api_key()
            api_base = self._resolve_api_base()

            kwargs: dict[str, Any] = {
                "model": model,
                "input": text,
                "voice": voice,
                "response_format": "wav",
            }
            if api_key:
                kwargs["api_key"] = api_key
            if api_base:
                kwargs["api_base"] = api_base
            if self.speed and self.speed != 1.0:
                kwargs["speed"] = self.speed

            response = litellm.speech(**kwargs)
            if hasattr(response, "content"):
                audio_bytes = response.content
            elif isinstance(response, bytes):
                audio_bytes = response
            else:
                logger.warning(f"Unexpected speech response type: {type(response)}")
                return None

            if not audio_bytes:
                return None

            # If already valid WAV bytes, return directly
            if audio_bytes.startswith(b"RIFF"):
                return audio_bytes

            # If MP3 or other format, transcode to standard WAV
            arr_sr = self._wav_to_audio_array(audio_bytes)
            if arr_sr is not None:
                arr, sr = arr_sr
                wav = self._audio_array_to_wav(arr, sr)
                if wav:
                    return wav

            return audio_bytes
        except Exception as e:
            logger.error(f"TTS API synthesis failed ({self.provider}): {e}", exc_info=True)
            return None

    def speak(self, text: str) -> None:
        """Push text to the TTS pipeline for synthesis and playback.

        Text is sanitized through tts_parser.sanitize_text() before being
        split on newlines and queued for the background worker.
        """
        if not self.enabled or not text.strip():
            return

        # Run through the unified text normalization pipeline
        from src.audio.tts_parser import sanitize_text
        safe_text = sanitize_text(text)

        if not safe_text.strip():
            return

        self._ensure_initialized()

        with self._lock:
            gen = self._generation
            self._interrupt_event.clear()
            for chunk in re.split(r"\n\n+", safe_text):
                chunk = chunk.strip()
                if chunk:
                    self.text_queue.put((gen, chunk))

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

        with self._lock:
            gen = self._generation
            self._interrupt_event.clear()
            for chunk in re.split(r"\n\n+", text):
                chunk = chunk.strip()
                if chunk:
                    self.text_queue.put((gen, chunk))

    def flush(self) -> None:
        """Clear all pending text and audio without stopping the threads.

        Use this when the user starts a new turn and old speech is no longer relevant.
        """
        with self._lock:
            self._generation += 1
        self._drain_queue(self.text_queue)
        self._drain_queue(self.audio_queue)

    def interrupt(self) -> None:
        """Immediately stop current playback and clear all pending speech.

        Use this when the user presses Escape/abort.
        """
        with self._lock:
            self._interrupt_event.set()
        self.flush()
        # If playback thread is active, it exclusively owns sd.stop() within its 15ms polling loop,
        # preventing cross-thread PortAudio race conditions. If not active, safely ensure hardware is stopped.
        if not (self.player_thread and self.player_thread.is_alive()):
            try:
                import sounddevice as sd
                sd.stop()
            except Exception:
                pass

    def _resolve_voice_pack(self, voice_spec: str | None = None) -> Any:
        """Resolve and cache a Kokoro voice embedding tensor in memory.

        Supports single voices (e.g. 'af_heart'), comma-separated voices
        (e.g. 'af_heart,af_nicole'), and weighted voice blends
        (e.g. 'af_heart(1)+af_nicole(5)'). Checks local HF cache first
        (local_files_only=True) to eliminate remote network pings.
        """
        spec = (voice_spec or self.voice).strip()
        if not spec:
            spec = "af_heart"

        with self._lock:
            if spec in self._voice_cache:
                return self._voice_cache[spec]

            if self.pipeline is None:
                if not self._ensure_pipeline():
                    return None

            try:
                import torch

                tokens = [t.strip() for t in re.split(r"[,+]", spec) if t.strip()]
                if not tokens:
                    tokens = ["af_heart"]

                components: list[tuple[str, float]] = []
                for token in tokens:
                    m = re.match(r"^([a-zA-Z0-9_\-]+)(?:\(([0-9.]+)\))?$", token)
                    if m:
                        v_name, weight_str = m.group(1), m.group(2)
                        weight = float(weight_str) if weight_str else 1.0
                        components.append((v_name, weight))
                    else:
                        components.append((token, 1.0))

                def load_single_tensor(v_name: str) -> Any:
                    if hasattr(self.pipeline, "voices") and isinstance(self.pipeline.voices, dict) and v_name in self.pipeline.voices:
                        return self.pipeline.voices[v_name]
                    if hasattr(self.pipeline, "load_single_voice") and callable(self.pipeline.load_single_voice):
                        try:
                            pack = self.pipeline.load_single_voice(v_name)
                            if hasattr(self.pipeline, "voices") and isinstance(self.pipeline.voices, dict):
                                self.pipeline.voices[v_name] = pack
                            return pack
                        except Exception:
                            pass
                    if v_name.endswith(".pt"):
                        path = v_name
                    else:
                        from huggingface_hub import hf_hub_download

                        repo = getattr(self.pipeline, "repo_id", "hexgrad/Kokoro-82M")
                        if not isinstance(repo, str):
                            repo = "hexgrad/Kokoro-82M"
                        try:
                            path = hf_hub_download(
                                repo_id=repo,
                                filename=f"voices/{v_name}.pt",
                                local_files_only=True,
                            )
                        except Exception:
                            path = hf_hub_download(
                                repo_id=repo,
                                filename=f"voices/{v_name}.pt",
                            )
                    pack = torch.load(path, weights_only=True)
                    if hasattr(self.pipeline, "voices") and isinstance(self.pipeline.voices, dict):
                        self.pipeline.voices[v_name] = pack
                    return pack

                if len(components) == 1 and components[0][1] == 1.0:
                    pack = load_single_tensor(components[0][0])
                else:
                    tensors = []
                    weights = []
                    for v_name, weight in components:
                        tensors.append(load_single_tensor(v_name))
                        weights.append(weight)

                    total_weight = sum(weights)
                    weighted_sum = sum(w * t for w, t in zip(weights, tensors))
                    pack = weighted_sum / (total_weight if total_weight > 0 else 1.0)

                device = getattr(getattr(self.pipeline, "model", None), "device", None)
                if device is not None and hasattr(pack, "to"):
                    pack = pack.to(device)

                self._voice_cache[spec] = pack
                return pack
            except Exception as e:
                logger.warning(f"Could not resolve voice pack for '{spec}': {e}")
                if self.pipeline is not None and hasattr(self.pipeline, "load_voice"):
                    try:
                        pack = self.pipeline.load_voice(spec)
                        self._voice_cache[spec] = pack
                        return pack
                    except Exception as fb_err:
                        logger.error(f"Fallback voice load failed: {fb_err}")
                        return None
                return None

    def _ensure_pipeline(self) -> bool:
        """Lazily initialize KPipeline if not already initialized."""
        if self.provider != "kokoro":
            return True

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
                    f"lang_code={self.lang_code}, speed={self.speed}, threads={self.torch_threads}"
                )
                return True
            except Exception as e:
                logger.warning(f"Could not initialize Kokoro pipeline: {e}")
                return False

    def _chunk_to_wav(self, chunk: Any) -> bytes | None:
        """Convert a single float32 audio chunk from KPipeline to 16-bit PCM WAV bytes."""
        try:
            import numpy as np

            if hasattr(chunk, "cpu"):
                chunk = chunk.cpu().numpy()
            elif not isinstance(chunk, np.ndarray):
                chunk = np.array(chunk, dtype=np.float32)

            if chunk.size == 0:
                return None

            return _float_to_wav_bytes(chunk, self.samplerate)
        except Exception as e:
            logger.error(f"_chunk_to_wav failed: {e}", exc_info=True)
            return None

    @staticmethod
    def _progressive_split_first_chunk(first_sent: str) -> tuple[str, str | None]:
        """Progressively isolate an initial clause for Chunk 0 if the first sentence is long.

        If first_sent is already compact (<= 16 words and <= 90 chars), returns it intact.
        Otherwise, attempts to split at:
        1. Punctuation mark (comma, semicolon, colon, em-dash) between words 4 and 14 (40-85 chars).
        2. Natural clause connector (prepositions, conjunctions, verbs) between words 6 and 14 (50-85 chars).
        3. Word boundary closest to 70 chars.

        Args:
            first_sent: The first sentence candidate for streaming.

        Returns:
            A tuple of (chunk_0, remainder_or_none).
        """
        words = first_sent.split()
        if len(words) <= 16 and len(first_sent) <= 90:
            return first_sent, None

        # 1. Punctuation break (comma, semicolon, colon, em-dash)
        for idx in range(min(len(words), 14)):
            if 4 <= idx <= 12:
                prefix = " ".join(words[: idx + 1])
                if 40 <= len(prefix) <= 85 and any(
                    words[idx].endswith(p) for p in (",", ";", ":", "—", "--")
                ):
                    remainder = " ".join(words[idx + 1 :])
                    return prefix, remainder

        # 2. Natural clause connector break
        connectors = {
            "require",
            "requires",
            "providing",
            "provides",
            "enabling",
            "enables",
            "ensuring",
            "ensures",
            "to",
            "and",
            "but",
            "or",
            "which",
            "that",
            "because",
            "while",
            "with",
            "for",
            "from",
            "into",
            "about",
            "after",
            "before",
        }

        for idx in range(6, min(14, len(words))):
            prefix = " ".join(words[:idx])
            if 50 <= len(prefix) <= 85 and words[idx].lower().strip(",.;:") in connectors:
                remainder = " ".join(words[idx:])
                return prefix, remainder

        # 3. Fallback: break at word boundary closest to 70 chars (between 50 and 85 chars)
        for idx in range(6, min(14, len(words))):
            prefix = " ".join(words[:idx])
            if 60 <= len(prefix) <= 80:
                remainder = " ".join(words[idx:])
                return prefix, remainder

        # 4. Safe fallback if words are very long: break at word 8 if available
        split_idx = min(8, len(words) - 1)
        if split_idx > 0:
            return " ".join(words[:split_idx]), " ".join(words[split_idx:])

        return first_sent, None

    def _split_stream_segments(
        self, text: str, split_pattern: str | None = None
    ) -> list[str]:
        """Split text into streaming segments with progressive first-chunk optimization.

        Isolates an initial clause of ~7-10 words (~60-75 chars) for Chunk 0 if the first
        sentence is long, ensuring Time to First Audio (TTFB) remains ~245-290ms regardless
        of total document length. Subsequent segments use standard sentence-level boundaries.
        """
        pattern = split_pattern or self.DEFAULT_STREAM_SPLIT_PATTERN
        sentences = [s.strip() for s in re.split(pattern, text) if s.strip()]
        if not sentences:
            return []

        c0, remainder = self._progressive_split_first_chunk(sentences[0])
        segments: list[str] = [c0]
        if remainder:
            segments.append(remainder)
        segments.extend(sentences[1:])
        return segments

    def iter_synthesize_wav(
        self, text: str, split_pattern: str | None = None
    ) -> Iterator[TTSChunkResult]:
        """Yields TTSChunkResult for each synthesized audio chunk as it becomes available.

        Uses progressive first-chunk splitting to yield Chunk 0 within ~245-290ms on CPU,
        allowing consumer clients to stream audio without waiting for the entire text.
        Inference lock is held strictly per chunk and released before yielding.
        """
        if not self.enabled or not text or not text.strip():
            return

        from src.audio.tts_parser import sanitize_text

        clean_text = sanitize_text(text)
        if not clean_text.strip():
            return

        pattern = split_pattern or self.DEFAULT_STREAM_SPLIT_PATTERN

        if self.provider != "kokoro":
            segments = self._split_stream_segments(clean_text, split_pattern=pattern)
            for sentence in segments:
                wav_bytes = self._synthesize_api(sentence)
                if wav_bytes:
                    yield TTSChunkResult(sentence=sentence, wav_bytes=wav_bytes)
            return

        if not self._ensure_pipeline():
            return

        try:
            import torch

            pack = self._resolve_voice_pack(self.voice)
            voice_target = pack if pack is not None else self.voice

            segments = self._split_stream_segments(clean_text, split_pattern=pattern)

            for segment in segments:
                # Acquire inference lock exclusively around each chunk's neural forward pass
                with self._inference_lock, torch.inference_mode():
                    seg_results = [
                        (
                            str(gs).strip(),
                            chunk.cpu().numpy() if hasattr(chunk, "cpu") else chunk,
                        )
                        for gs, _ps, chunk in self.pipeline(
                            segment,
                            voice=voice_target,
                            speed=self.speed,
                            split_pattern=None,
                        )
                        if chunk is not None
                    ]

                # Lock is released before encoding and yielding to the caller
                for gs, audio_data in seg_results:
                    wav_bytes = self._chunk_to_wav(audio_data)
                    if wav_bytes:
                        yield TTSChunkResult(sentence=gs, wav_bytes=wav_bytes)
        except Exception as e:
            logger.error(f"iter_synthesize_wav failed: {e}", exc_info=True)

    def synthesize_wav(self, text: str) -> bytes | None:
        """Synthesize speech audio for the provided text and return WAV bytes in memory.

        For Kokoro: converts float32 audio chunks generated by KPipeline to 16-bit PCM WAV.
        For API providers: calls the speech API and returns standardized WAV bytes.
        Does not queue to sounddevice or background playback threads.
        """
        if not self.enabled or not text or not text.strip():
            return None

        from src.audio.tts_parser import sanitize_text

        clean_text = sanitize_text(text)
        if not clean_text.strip():
            return None

        if self.provider != "kokoro":
            return self._synthesize_api(clean_text)

        if not self._ensure_pipeline():
            return None

        try:
            import numpy as np
            import torch

            pack = self._resolve_voice_pack(self.voice)
            voice_target = pack if pack is not None else self.voice

            with self._inference_lock, torch.inference_mode():
                generator = self.pipeline(
                    clean_text,
                    voice=voice_target,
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

                return _float_to_wav_bytes(full_audio, self.samplerate)
        except Exception as e:
            logger.error(f"synthesize_wav failed: {e}", exc_info=True)
            return None

    def _process_queue(self) -> None:
        """Worker thread: consume text, generate audio via KPipeline or API, queue for playback."""
        # Import heavy libraries here in the background thread to avoid blocking the UI
        global torch, sd, KPipeline
        import sounddevice as sd

        if self.provider == "kokoro":
            import torch
            from kokoro import KPipeline
            self._ensure_pipeline()

        while not self._stop_event.is_set():
            try:
                item = self.text_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if isinstance(item, tuple):
                item_gen, text = item
            else:
                item_gen, text = self._generation, item

            # Skip if interrupted while waiting or superseded by a newer generation
            if self._interrupt_event.is_set() or self._generation != item_gen:
                continue

            try:
                if self.provider == "kokoro":
                    if self.pipeline is None:
                        continue

                    pack = self._resolve_voice_pack(self.voice)
                    voice_target = pack if pack is not None else self.voice

                    segments = self._split_stream_segments(text, self.split_pattern)
                    for seg in segments:
                        if self._interrupt_event.is_set() or self._generation != item_gen:
                            break

                        with self._inference_lock, torch.inference_mode():
                            seg_audios = [
                                audio.cpu().numpy() if hasattr(audio, "cpu") else audio
                                for _gs, _ps, audio in self.pipeline(
                                    seg,
                                    voice=voice_target,
                                    speed=self.speed,
                                    split_pattern=None,
                                )
                                if audio is not None
                            ]

                        for audio in seg_audios:
                            if self._interrupt_event.is_set() or self._generation != item_gen:
                                break
                            self.audio_queue.put((item_gen, audio))
                else:
                    segments = self._split_stream_segments(text, self.split_pattern)
                    for sentence in segments:
                        if self._interrupt_event.is_set() or self._generation != item_gen:
                            break
                        wav_bytes = self._synthesize_api(sentence)
                        if (
                            wav_bytes
                            and not self._interrupt_event.is_set()
                            and self._generation == item_gen
                        ):
                            decoded = self._wav_to_audio_array(wav_bytes)
                            if decoded is not None:
                                self.audio_queue.put((item_gen, decoded))

            except Exception as e:
                logger.error(f"TTS generation failed: {e}")

    def _playback_worker(self) -> None:
        """Player thread: dequeue and play audio chunks sequentially."""
        import sounddevice as sd

        while not self._stop_event.is_set():
            try:
                item = self.audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], int) and not isinstance(item[1], int):
                item_gen, audio = item
            else:
                item_gen, audio = self._generation, item

            # Skip playback if interrupted or superseded by a newer generation
            if self._interrupt_event.is_set() or self._generation != item_gen:
                continue

            try:
                if isinstance(audio, tuple):
                    audio_data, sr = audio
                else:
                    audio_data, sr = audio, self.samplerate

                sd.play(audio_data, samplerate=sr)
                # Poll for completion so we can respond to interrupts quickly
                stream = sd.get_stream()
                while stream is not None and stream.active:
                    if self._interrupt_event.is_set() or self._generation != item_gen:
                        sd.stop()
                        break
                    self._stop_event.wait(timeout=0.015)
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
TTSEngine = KokoroTTS

# ── TTS synthesis cache ──────────────────────────────────────────────────
# LRU-style dict keyed on SHA-256 of the input text.
# Avoids re-synthesizing the same response when the user clicks "Read" again.
_TTS_CACHE: dict[str, bytes] = {}
_TTS_CACHE_MAX = 32
_tts_cache_lock = threading.Lock()


def _tts_cache_key(
    text: str,
    voice: str | None = None,
    speed: float | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> str:
    """Derive SHA-256 cache key for input text and synthesis parameters."""
    v = voice if voice is not None else getattr(tts, "voice", "af_heart")
    s = speed if speed is not None else getattr(tts, "speed", 1.2)
    p = provider if provider is not None else getattr(tts, "provider", "kokoro")
    m = model if model is not None else getattr(tts, "model", "tts-1")
    payload = f"{p}|{m}|{v}|{s:.2f}|{text}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
    """Load the Kokoro pipeline, cache active voice embedding, and warm neural
    kernels in a background thread so the first request pays zero cold-start delay."""
    try:
        if tts.enabled:
            initialized = tts._ensure_pipeline()
            if initialized and tts.provider == "kokoro" and tts.pipeline is not None:
                try:
                    pack = tts._resolve_voice_pack(tts.voice)
                    if pack is not None:
                        import torch

                        with tts._inference_lock, torch.inference_mode():
                            _, tokens = tts.pipeline.g2p("Warm.")
                            for _gs, ps, _tks in tts.pipeline.en_tokenize(tokens):
                                if ps:
                                    _ = tts.pipeline.infer(
                                        tts.pipeline.model, ps, pack, tts.speed
                                    )
                except Exception as inner_e:
                    logger.debug("TTS micro-inference warm-up skipped: %s", inner_e)
            logger.info("TTS pipeline pre-warmed")
    except Exception as e:
        logger.debug("TTS pre-warm skipped: %s", e)


_prewarm_tts = prewarm_tts

__all__ = [
    "_TTS_CACHE",
    "KokoroTTS",
    "TTSChunkResult",
    "TTSEngine",
    "_prewarm_tts",
    "_tts_cache_get",
    "_tts_cache_key",
    "_tts_cache_put",
    "prewarm_tts",
    "tts",
]
