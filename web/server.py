# Citrine v0.3.0
# web/server.py
# Purpose: FastAPI application — WebSocket endpoint that bridges the
#          ReActAgent to a browser-based frontend via JSON events.
#

import asyncio
import logging
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from src.core.commands import COMMAND_REGISTRY
from src.core import config as citrine_config
from web.session import (
    WebSession,
    WORKSPACE_ROOT,
    CITRINE_INSTALL_DIR,
    list_sessions,
    load_session_history,
    delete_session,
    get_system_info,
    get_memory_metrics,
    get_pulled_models,
)

logger = logging.getLogger("citrine.web.server")

app = FastAPI(title="Citrine Web UI", version="0.3.0")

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
    """List pulled models and current active model."""
    models = await get_pulled_models()
    current = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "qwen3.5_9b_citrine:latest")
    active_sess = get_active_session()
    if active_sess:
        current = active_sess.kernel.config.get("citrine_model", current)
    return {"models": models, "current_model": current}


@app.post("/api/models/select")
async def api_select_model(req: SelectModelRequest):
    """Switch active model across active sessions and update runtime config."""
    new_model = req.model.strip()
    if not new_model:
        raise HTTPException(status_code=400, detail="Model name cannot be empty")

    for sess in ACTIVE_SESSIONS.values():
        sess.set_model(new_model)

    kernel_cfg = citrine_config.raw().get("kernel")
    if isinstance(kernel_cfg, dict):
        kernel_cfg["citrine_model"] = new_model

    return {"status": "ok", "model": new_model}


@app.get("/api/system/capabilities")
async def api_get_capabilities():
    """Return current tools, skills, and disabled states."""
    active_sess = get_active_session()
    info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
    disabled_tools = sorted(list(active_sess.disabled_tools)) if active_sess else info.get("disabled_tools", [])
    disabled_skills = sorted(list(active_sess.disabled_skills)) if active_sess else []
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

    if not ACTIVE_SESSIONS and req.kind == "tool":
        from src.tools.tool_executor import registry
        registry.set_tool_state(req.name, req.enabled)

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

    if not ACTIVE_SESSIONS and kind == "tool":
        from src.tools.tool_executor import registry
        if req.enabled:
            registry.enable_all_tools()
        else:
            registry.disable_all_tools()

    return {"status": "ok", "kind": req.kind, "enabled": req.enabled}


@app.post("/api/tts")
async def api_synthesize_tts(req: TTSRequest):
    """Synthesize speech on demand using Kokoro and return WAV audio bytes."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        from src.audio.tts_engine import tts
        if not tts.enabled:
            raise HTTPException(status_code=503, detail="TTS is disabled")

        wav_bytes = await asyncio.to_thread(tts.synthesize_wav, req.text)
        if not wav_bytes:
            raise HTTPException(status_code=503, detail="TTS synthesis failed or unavailable")
        return Response(content=wav_bytes, media_type="audio/wav")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("TTS synthesis error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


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
    await ws.accept()
    logger.info("WebSocket connected (session_id=%s)", session_id or "<new>")

    session = WebSession(session_id=session_id or None)
    try:
        await session.initialize()
        ACTIVE_SESSIONS[session.session_id] = session
    except Exception as e:
        logger.error("Failed to initialize session: %s", e, exc_info=True)
        await ws.send_json({"type": "error", "text": f"Session init failed: {e}"})
        await ws.close()
        return

    # Send the session ID, command list, memory state, and capability states back
    info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
    await ws.send_json({
        "type": "session_init",
        "session_id": session.session_id,
        "model": session.kernel.config.get("citrine_model", "unknown"),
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
            except WebSocketDisconnect:
                raise
            except Exception as e:
                logger.error("Error draining event: %s", e)
                break

    drainer = asyncio.create_task(drain_events())

    try:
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

                # Run the agent turn as a task so we can cancel it on abort
                session._active_task = asyncio.create_task(
                    session.submit_message(content)
                )
                try:
                    await session._active_task
                except asyncio.CancelledError:
                    logger.info("Agent turn cancelled")
                finally:
                    session._active_task = None

            elif msg_type == "abort":
                session.abort()

            elif msg_type == "command":
                command = data.get("command", "")
                if not session.handle_command(command):
                    session.bridge.warn(f"Unknown command: {command}")

            elif msg_type == "select_model":
                model_name = data.get("model", "").strip()
                if model_name:
                    session.set_model(model_name)
                    await ws.send_json({"type": "model_changed", "model": model_name})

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

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected (session=%s)", session.session_id)
    except Exception as e:
        logger.error("WebSocket error: %s", e, exc_info=True)
    finally:
        ACTIVE_SESSIONS.pop(session.session_id, None)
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
