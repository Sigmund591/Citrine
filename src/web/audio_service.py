# Citrine v0.5.0
# src/web/audio_service.py
# Purpose: On-demand and streaming TTS endpoints with in-memory LRU caching.

import asyncio
import base64
import hashlib
import io
import json
import logging
import threading
import wave

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

logger = logging.getLogger("citrine.web.audio_service")

__all__ = [
    "router",
    "prewarm_tts",
    "TTSRequest",
    "_TTS_CACHE",
    "_tts_cache_key",
    "_tts_cache_get",
    "_tts_cache_put",
]

# ── TTS synthesis cache ──────────────────────────────────────────────────
# LRU-style dict keyed on SHA-256 of the input text.
# Avoids re-synthesizing the same response when the user clicks "Read" again.
_TTS_CACHE: dict[str, bytes] = {}
_TTS_CACHE_MAX = 32
_tts_cache_lock = threading.Lock()


def _tts_cache_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tts_cache_get(key: str) -> bytes | None:
    with _tts_cache_lock:
        return _TTS_CACHE.get(key)


def _tts_cache_put(key: str, wav: bytes) -> None:
    with _tts_cache_lock:
        if len(_TTS_CACHE) >= _TTS_CACHE_MAX:
            oldest = next(iter(_TTS_CACHE))
            del _TTS_CACHE[oldest]
        _TTS_CACHE[key] = wav


def prewarm_tts() -> None:
    """Load the Kokoro pipeline in a background thread so the first
    /api/tts request doesn't pay the cold-start penalty."""
    try:
        from src.audio.tts_engine import tts

        if tts.enabled:
            tts._ensure_pipeline()
            logger.info("TTS pipeline pre-warmed")
    except Exception as e:
        logger.debug("TTS pre-warm skipped: %s", e)


class TTSRequest(BaseModel):
    text: str


router = APIRouter(tags=["tts"])


@router.post("/api/tts")
async def api_synthesize_tts(req: TTSRequest):
    """Synthesize speech on demand using Kokoro and return WAV audio bytes.

    Results are cached in-memory (keyed on SHA-256 of the input text) so that
    repeated clicks of the "Read" button return instantly.
    """
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        from src.audio.tts_engine import tts

        if not tts.enabled:
            raise HTTPException(status_code=503, detail="TTS is disabled")

        cache_key = _tts_cache_key(text)
        cached = _tts_cache_get(cache_key)
        if cached is not None:
            return Response(content=cached, media_type="audio/wav")

        wav_bytes = await asyncio.to_thread(tts.synthesize_wav, text)
        if not wav_bytes:
            raise HTTPException(status_code=503, detail="TTS synthesis failed or unavailable")

        _tts_cache_put(cache_key, wav_bytes)
        return Response(content=wav_bytes, media_type="audio/wav")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("TTS synthesis error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/tts/stream")
async def api_synthesize_tts_stream(req: TTSRequest):
    """Stream speech audio chunks incrementally as NDJSON lines.

    Each line is JSON: {"idx": int, "text": str, "audio": "<base64_wav>"}
    Enables low-latency playback where chunk 0 arrives within ~400ms.
    """
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        from src.audio.tts_engine import tts

        if not tts.enabled:
            raise HTTPException(status_code=503, detail="TTS is disabled")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("TTS import error: %s", e, exc_info=True)
        raise HTTPException(status_code=503, detail="TTS unavailable")

    cache_key = _tts_cache_key(text)
    cached = _tts_cache_get(cache_key)
    if cached is not None:
        async def cached_stream():
            payload = json.dumps({
                "idx": 0,
                "text": text,
                "audio": base64.b64encode(cached).decode("ascii"),
            }) + "\n"
            yield payload.encode("utf-8")

        return StreamingResponse(cached_stream(), media_type="application/x-ndjson")

    async def audio_chunk_generator():
        queue: asyncio.Queue[tuple[int, str, str] | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        stop_event = threading.Event()
        collected_chunks: list[bytes] = []

        def worker():
            try:
                for idx, (sentence, wav_bytes) in enumerate(tts.iter_synthesize_wav(text)):
                    if stop_event.is_set():
                        break
                    collected_chunks.append(wav_bytes)
                    b64_audio = base64.b64encode(wav_bytes).decode("ascii")
                    loop.call_soon_threadsafe(queue.put_nowait, (idx, sentence, b64_audio))
            except Exception as exc:
                logger.error("iter_synthesize_wav worker failed: %s", exc, exc_info=True)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        worker_thread = threading.Thread(target=worker, daemon=True, name="TTS_Stream_Worker")
        worker_thread.start()

        completed_cleanly = False
        try:
            while True:
                item = await queue.get()
                if item is None:
                    completed_cleanly = True
                    break
                idx, sentence, b64_audio = item
                line = json.dumps({"idx": idx, "text": sentence, "audio": b64_audio}) + "\n"
                yield line.encode("utf-8")
        except (asyncio.CancelledError, Exception):
            stop_event.set()
            raise
        finally:
            stop_event.set()
            if completed_cleanly and collected_chunks:
                try:
                    pcm_frames = []
                    for c in collected_chunks:
                        with wave.open(io.BytesIO(c), "rb") as wf:
                            pcm_frames.append(wf.readframes(wf.getnframes()))
                    out_buf = io.BytesIO()
                    with wave.open(out_buf, "wb") as out_wf:
                        out_wf.setnchannels(1)
                        out_wf.setsampwidth(2)
                        out_wf.setframerate(tts.samplerate)
                        out_wf.writeframes(b"".join(pcm_frames))
                    _tts_cache_put(cache_key, out_buf.getvalue())
                except Exception as cache_err:
                    logger.debug("Failed to cache combined streaming WAV: %s", cache_err)

    return StreamingResponse(audio_chunk_generator(), media_type="application/x-ndjson")
