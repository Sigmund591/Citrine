# Citrine v0.3.0
# web/server.py
# Purpose: FastAPI application — WebSocket endpoint that bridges the
#          ReActAgent to a browser-based frontend via JSON events.
#

import asyncio
import base64
import hashlib
import json
import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import urllib.parse

import uvicorn  # noqa: E402
from fastapi import (  # noqa: E402
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import (  # noqa: E402
    FileResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

try:
    from uvicorn.protocols.utils import ClientDisconnected  # noqa: E402
except ImportError:
    ClientDisconnected = WebSocketDisconnect

try:
    from websockets.exceptions import ConnectionClosed, InvalidState  # noqa: E402
except ImportError:
    ConnectionClosed = WebSocketDisconnect
    InvalidState = WebSocketDisconnect

from src.core import config as citrine_config  # noqa: E402
from src.core.commands import COMMAND_REGISTRY  # noqa: E402
from web.session import (  # noqa: E402
    CITRINE_INSTALL_DIR,
    WORKSPACE_ROOT,
    WebSession,
    delete_session,
    list_sessions,
    load_session_history,
)
from web.system_telemetry import (  # noqa: E402
    get_memory_metrics,
    get_pulled_models,
    get_system_info,
)

logger = logging.getLogger("citrine.web.server")



def _prewarm_tts() -> None:
    """Load the Kokoro pipeline in a background thread so the first
    /api/tts request doesn't pay the cold-start penalty."""
    try:
        from src.audio.tts_engine import tts
        if tts.enabled:
            tts._ensure_pipeline()
            logger.info("TTS pipeline pre-warmed")
    except Exception as e:
        logger.debug("TTS pre-warm skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=_prewarm_tts, daemon=True, name="TTS_Prewarm").start()
    yield


app = FastAPI(title="Citrine Web UI", version="0.3.0", lifespan=lifespan)


def is_allowed_origin(origin: str | None) -> bool:
    """Validate whether an Origin or Referer URI is authorized to access the Web UI."""
    if not origin:
        return True
    try:
        parsed = urllib.parse.urlsplit(origin)
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return False
        allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
        allowed_origins = set(citrine_config.get("web.allowed_origins", []))
        return hostname in allowed_hosts or origin in allowed_origins
    except Exception:
        return False


@app.middleware("http")
async def validate_origin_middleware(request: Request, call_next):
    """Reject cross-origin HTTP requests and state mutations from unauthorized origins."""
    # Defend against browser cross-site requests via Fetch Metadata
    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site == "cross-site":
        logger.warning(
            "Rejected cross-site HTTP request via Sec-Fetch-Site header: %s %s",
            request.method,
            request.url.path,
        )
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: Cross-site request rejected."},
        )

    origin = request.headers.get("origin")
    if origin and not is_allowed_origin(origin):
        logger.warning("Rejected cross-origin HTTP request from unauthorized origin: %s", origin)
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: Cross-origin request rejected."},
        )

    # For mutating requests (POST, PUT, DELETE, PATCH), verify Referer if Origin is omitted
    if request.method in ("POST", "PUT", "DELETE", "PATCH") and not origin:
        referer = request.headers.get("referer")
        if referer and not is_allowed_origin(referer):
            logger.warning("Rejected mutating HTTP request from unauthorized referer: %s", referer)
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden: Cross-origin request rejected."},
            )

    return await call_next(request)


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

# ── Static file serving ──────────────────────────────────────────────────

FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"

# Serve the React SPA's index.html at the root
@app.get("/")
async def serve_spa():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return {"error": "Frontend not built. Run: cd web/frontend && npm run build"}


# Mount static assets (JS, CSS, images) under /assets
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


# ── REST API: Sessions & Commands ─────────────────────────────────────────

@app.get("/api/sessions")
async def api_list_sessions():
    """List all available past sessions with summary metadata."""
    return {"sessions": list_sessions(WORKSPACE_ROOT)}


@app.get("/api/sessions/{session_id}/history")
async def api_get_session_history(session_id: str):
    """Retrieve reconstructed turn history for a past session."""
    try:
        turns = load_session_history(WORKSPACE_ROOT, session_id)
        return {"sessionId": session_id, "turns": turns}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/sessions")
async def api_create_session():
    """Generate a new session ID for a fresh conversation."""
    new_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    return {"sessionId": new_id}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    """Delete a past session folder from disk."""
    try:
        deleted = delete_session(WORKSPACE_ROOT, session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"success": True, "sessionId": session_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class RollbackSessionRequest(BaseModel):
    turn_number: int


@app.post("/api/sessions/{session_id}/rollback")
async def api_rollback_session(session_id: str, req: RollbackSessionRequest):
    """Rollback a session to a specific turn number, reverting workspace changes."""
    if session_id in ACTIVE_SESSIONS:
        sess = ACTIVE_SESSIONS[session_id]
        res = sess.rollback_turn(req.turn_number)
        return res

    # Offline session rollback
    try:
        import shutil

        from src.agents.session_log import SessionLog
        from src.core.checkpoint import checkpoint_mgr

        reverted_files = checkpoint_mgr.rollback_to_checkpoint(
            WORKSPACE_ROOT, session_id, req.turn_number
        )

        turns_dir = WORKSPACE_ROOT / ".citrine" / "sessions" / session_id / "turns"
        if turns_dir.exists():
            for t_dir in sorted(turns_dir.glob("turn_*")):
                ch_file = t_dir / "chat_history.json"
                if ch_file.exists():
                    try:
                        s_log = SessionLog.from_disk(ch_file)
                        max_t = max((e.turn for e in s_log.events), default=0)
                        if max_t >= req.turn_number:
                            shutil.rmtree(t_dir, ignore_errors=True)
                    except Exception as e:
                        logger.warning("Error inspecting turn dir %s during rollback: %s", t_dir, e)

        new_turns = load_session_history(WORKSPACE_ROOT, session_id)
        return {
            "success": True,
            "sessionId": session_id,
            "target_turn": req.turn_number,
            "turns": new_turns,
            "reverted_files": reverted_files,
        }
    except Exception as e:
        logger.error("Failed to rollback session %s: %s", session_id, e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/commands")
async def api_list_commands():
    """List registered slash commands with description and aliases."""
    return [
        {
            "name": cmd.name,
            "description": cmd.description,
            "aliases": list(cmd.aliases),
        }
        for cmd in COMMAND_REGISTRY
    ]


@app.get("/api/system/info")
async def api_get_system_info():
    """System information, murmurs, tools, and skills for dashboard banner."""
    return get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)


@app.get("/api/system/state")
async def api_get_system_state():
    """Live system state including memory metrics."""
    return {
        "memory": get_memory_metrics(WORKSPACE_ROOT),
    }


class TTSRequest(BaseModel):
    text: str


class SelectModelRequest(BaseModel):
    model: str
    backend: str | None = None


class ToggleCapabilityRequest(BaseModel):
    kind: str  # "tool" or "skill"
    name: str
    enabled: bool


class ToggleAllCapabilitiesRequest(BaseModel):
    kind: str  # "tools" or "skills"
    enabled: bool
    items: list[str] = []


ACTIVE_SESSIONS: dict[str, WebSession] = {}


def get_active_session(session_id: str | None = None) -> WebSession | None:
    """Return the targeted active session, or the most recent active session."""
    if session_id and session_id in ACTIVE_SESSIONS:
        return ACTIVE_SESSIONS[session_id]
    if ACTIVE_SESSIONS:
        return next(iter(ACTIVE_SESSIONS.values()))
    return None


@app.get("/api/models")
async def api_get_models():
    """List available models across backends and current active model."""
    citrine_config.reload()
    models = await get_pulled_models()
    current = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "qwen3.5_9b_citrine:latest")
    active_backend = citrine_config.get("kernel.active_backend") or citrine_config.get("kernel.backend", "ollama")
    active_sess = get_active_session()
    if active_sess:
        current = active_sess.kernel.config.get("citrine_model", current)
        active_backend = active_sess.kernel.backend
    return {"models": models, "current_model": current, "active_backend": active_backend}


@app.post("/api/models/select")
async def api_select_model(req: SelectModelRequest):
    """Switch active model across active sessions and update runtime config."""
    new_model = req.model.strip()
    if not new_model:
        raise HTTPException(status_code=400, detail="Model name cannot be empty")

    new_backend = req.backend.strip() if req.backend else None

    for sess in ACTIVE_SESSIONS.values():
        sess.set_model(new_model, backend=new_backend)

    kernel_cfg = citrine_config.raw().get("kernel")
    if isinstance(kernel_cfg, dict):
        kernel_cfg["citrine_model"] = new_model
        if new_backend:
            kernel_cfg["backend"] = new_backend
            kernel_cfg["active_backend"] = new_backend

    return {"status": "ok", "model": new_model, "backend": new_backend}


@app.get("/api/system/capabilities")
async def api_get_capabilities():
    """Return current tools, skills, and disabled states."""
    active_sess = get_active_session()
    info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
    disabled_tools = sorted(list(active_sess.disabled_tools)) if active_sess else info.get("disabled_tools", [])
    disabled_skills = sorted(list(active_sess.disabled_skills)) if active_sess else info.get("disabled_skills", [])
    return {
        "tools": info.get("tools", []),
        "skills": info.get("skills", []),
        "disabled_tools": disabled_tools,
        "disabled_skills": disabled_skills,
        "model": active_sess.kernel.config.get("citrine_model") if active_sess else info.get("model"),
    }


@app.post("/api/system/capabilities/toggle")
async def api_toggle_capability(req: ToggleCapabilityRequest):
    """Toggle an individual tool or skill on/off."""
    if req.kind not in ("tool", "skill"):
        raise HTTPException(status_code=400, detail="Kind must be 'tool' or 'skill'")

    for sess in ACTIVE_SESSIONS.values():
        if req.kind == "tool":
            sess.toggle_tool(req.name, req.enabled)
        elif req.kind == "skill":
            sess.toggle_skill(req.name, req.enabled)

    if not ACTIVE_SESSIONS:
        from src.tools.tool_executor import registry
        if req.kind == "tool":
            registry.set_tool_state(req.name, req.enabled)
        elif req.kind == "skill":
            registry.set_skill_state(req.name, req.enabled)

    return {"status": "ok", "kind": req.kind, "name": req.name, "enabled": req.enabled}


@app.post("/api/system/capabilities/toggle-all")
async def api_toggle_all_capabilities(req: ToggleAllCapabilitiesRequest):
    """Enable or disable all tools or skills in bulk."""
    kind = req.kind.rstrip("s")
    if kind not in ("tool", "skill"):
        raise HTTPException(status_code=400, detail="Kind must be 'tool'/'tools' or 'skill'/'skills'")

    for sess in ACTIVE_SESSIONS.values():
        if kind == "tool":
            sess.toggle_all_tools(req.enabled)
        elif kind == "skill":
            sess.toggle_all_skills(req.enabled, req.items)

    if not ACTIVE_SESSIONS:
        from src.tools.tool_executor import registry
        if kind == "tool":
            if req.enabled:
                registry.enable_all_tools()
            else:
                registry.disable_all_tools()
        elif kind == "skill":
            if req.enabled:
                registry.enable_all_skills()
            else:
                registry.disable_all_skills(req.items)

    return {"status": "ok", "kind": req.kind, "enabled": req.enabled}


@app.post("/api/tts")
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


@app.post("/api/tts/stream")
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
                    import io
                    import wave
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


# ── WebSocket endpoint ───────────────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, session_id: str = ""):
    """Main agent ↔ browser communication channel.

    Protocol:
      Client → Server (JSON):
        {"type": "user_message", "content": "..."}
        {"type": "command", "command": "/clear"}
        {"type": "abort"}

      Server → Client (JSON):
        All events defined in WebUIBridge (see web/bridge.py)
        Plus: {"type": "turn_complete"} when a turn finishes
              {"type": "error", "text": "..."} for protocol errors
    """
    origin = ws.headers.get("origin")
    if origin and not is_allowed_origin(origin):
        logger.warning("Rejected WebSocket handshake from unauthorized origin: %s", origin)
        await ws.close(code=1008)
        return

    await ws.accept()
    logger.info("WebSocket connected (session_id=%s)", session_id or "<new>")

    session = WebSession(session_id=session_id or None)
    drainer: asyncio.Task | None = None

    try:
        try:
            await session.initialize()
            ACTIVE_SESSIONS[session.session_id] = session
        except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
            raise
        except Exception as e:
            logger.error("Failed to initialize session: %s", e, exc_info=True)
            try:
                await ws.send_json({"type": "error", "text": f"Session init failed: {e}"})
                await ws.close()
            except Exception:
                pass
            return

        # Send the session ID, command list, memory state, and capability states back
        info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        await ws.send_json({
            "type": "session_init",
            "session_id": session.session_id,
            "model": session.kernel.config.get("citrine_model", "unknown"),
            "backend": session.kernel.backend,
            "commands": [
                {
                    "name": cmd.name,
                    "description": cmd.description,
                    "aliases": list(cmd.aliases),
                }
                for cmd in COMMAND_REGISTRY
            ],
            "memory": get_memory_metrics(WORKSPACE_ROOT),
            "tools": info.get("tools", []),
            "skills": info.get("skills", []),
            "disabled_tools": sorted(list(session.disabled_tools)),
            "disabled_skills": sorted(list(session.disabled_skills)),
        })

        # Two concurrent tasks:
        # 1. _reader: reads JSON messages from the browser
        # 2. _drainer: forwards bridge events to the browser
        #
        # The drainer runs continuously. The reader dispatches user messages
        # to the agent, which pushes events into the bridge queue.

        async def drain_events():
            """Continuously drain the bridge queue and send events to the client."""
            while True:
                try:
                    event = await session.bridge.drain()
                    await ws.send_json(event)
                except asyncio.CancelledError:
                    # Flush remaining events before exit
                    while True:
                        remaining = session.bridge.drain_nowait()
                        if remaining is None:
                            break
                        try:
                            await ws.send_json(remaining)
                        except Exception:
                            break
                    raise
                except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
                    raise
                except Exception as e:
                    logger.error("Error draining event: %s", e)
                    break

        drainer = asyncio.create_task(drain_events())

        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "")

            if msg_type == "user_message":
                content = data.get("content", "").strip()
                if not content:
                    continue

                # Check for slash commands first
                if content.startswith("/") and session.handle_command(content):
                    # Command handled — drain any resulting events
                    continue

                if session._active_task and not session._active_task.done():
                    session.bridge.warn("Agent is already running a turn.")
                    continue

                # Run the agent turn as a task so we can cancel it on abort and receive concurrent messages
                async def _run_agent_turn(msg: str) -> None:
                    try:
                        await session.submit_message(msg)
                    except asyncio.CancelledError:
                        logger.info("Agent turn cancelled")
                    except Exception as e:
                        logger.error("Agent turn failed: %s", e, exc_info=True)
                    finally:
                        session._active_task = None

                session._active_task = asyncio.create_task(_run_agent_turn(content))

            elif msg_type == "approval_response":
                tool_call_id = data.get("tool_call_id", "")
                decision = data.get("decision", "reject")
                session.bridge.resolve_approval(tool_call_id, decision)

            elif msg_type == "abort":
                session.abort()

            elif msg_type == "rollback_turn":
                turn_number = int(data.get("turn_number", 1))
                session.rollback_turn(turn_number)

            elif msg_type == "command":
                command = data.get("command", "")
                if not session.handle_command(command):
                    session.bridge.warn(f"Unknown command: {command}")

            elif msg_type == "select_model":
                model_name = data.get("model", "").strip()
                backend_name = data.get("backend", "").strip() or None
                if model_name:
                    session.set_model(model_name, backend=backend_name)
                    await ws.send_json({
                        "type": "model_changed",
                        "model": model_name,
                        "backend": session.kernel.backend,
                    })

            elif msg_type == "toggle_tool":
                name = data.get("name", "")
                enabled = data.get("enabled", True)
                session.toggle_tool(name, enabled)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(list(session.disabled_tools)),
                    "disabled_skills": sorted(list(session.disabled_skills)),
                })

            elif msg_type == "toggle_all_tools":
                enabled = data.get("enabled", True)
                session.toggle_all_tools(enabled)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(list(session.disabled_tools)),
                    "disabled_skills": sorted(list(session.disabled_skills)),
                })

            elif msg_type == "toggle_skill":
                name = data.get("name", "")
                enabled = data.get("enabled", True)
                session.toggle_skill(name, enabled)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(list(session.disabled_tools)),
                    "disabled_skills": sorted(list(session.disabled_skills)),
                })

            elif msg_type == "toggle_all_skills":
                enabled = data.get("enabled", True)
                skills = data.get("skills", [])
                session.toggle_all_skills(enabled, skills)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(list(session.disabled_tools)),
                    "disabled_skills": sorted(list(session.disabled_skills)),
                })

            else:
                logger.warning("Unknown message type: %s", msg_type)

    except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
        logger.info("WebSocket disconnected (session=%s)", session.session_id)
    except Exception as e:
        logger.error("WebSocket error: %s", e, exc_info=True)
    finally:
        ACTIVE_SESSIONS.pop(session.session_id, None)
        if drainer is not None:
            drainer.cancel()
            try:
                await drainer
            except asyncio.CancelledError:
                pass
        await session.shutdown()
        logger.info("Session %s cleaned up", session.session_id)


# ── Entry point ──────────────────────────────────────────────────────────

def main():
    """Run the web server. Usage: PYTHONPATH=. python -m web.server"""
    uvicorn.run(
        "web.server:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
