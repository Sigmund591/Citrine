# Citrine v0.5.0
# web/api_router.py
# Purpose: REST API endpoints for sessions, commands, models, and capabilities.

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.core import config as citrine_config
from src.core.commands import COMMAND_REGISTRY
from web.session_store import (
    CITRINE_INSTALL_DIR,
    WORKSPACE_ROOT,
    delete_session,
    list_sessions,
    load_session_history,
    rollback_session,
)
from web.state import ACTIVE_SESSIONS, get_active_session
from web.system_telemetry import (
    get_memory_metrics,
    get_pulled_models,
    get_system_info,
)

logger = logging.getLogger("citrine.web.api_router")

__all__ = [
    "router",
    "RollbackSessionRequest",
    "SelectModelRequest",
    "ToggleCapabilityRequest",
    "ToggleAllCapabilitiesRequest",
]

router = APIRouter()


# ── Request Models ────────────────────────────────────────────────────────

class RollbackSessionRequest(BaseModel):
    turn_number: int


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


# ── REST API: Sessions & Commands ─────────────────────────────────────────

@router.get("/api/sessions")
async def api_list_sessions():
    """List all available past sessions with summary metadata."""
    return {"sessions": list_sessions(WORKSPACE_ROOT)}


@router.get("/api/sessions/{session_id}/history")
async def api_get_session_history(session_id: str):
    """Retrieve reconstructed turn history for a past or active session."""
    try:
        turns = load_session_history(WORKSPACE_ROOT, session_id)
        active = ACTIVE_SESSIONS.get(session_id)
        is_busy = bool(active and active._active_task and not active._active_task.done())
        return {"sessionId": session_id, "turns": turns, "isBusy": is_busy}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/sessions")
async def api_create_session():
    """Generate a new session ID for a fresh conversation."""
    new_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    return {"sessionId": new_id}


@router.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    """Delete a past session from disk and memory."""
    try:
        active = ACTIVE_SESSIONS.pop(session_id, None)
        if active:
            await active.shutdown()
        deleted = delete_session(WORKSPACE_ROOT, session_id)
        if not deleted and not active:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"success": True, "sessionId": session_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/sessions/{session_id}/rollback")
async def api_rollback_session(session_id: str, req: RollbackSessionRequest):
    """Rollback a session to a specific turn number, reverting workspace changes."""
    if session_id in ACTIVE_SESSIONS:
        sess = ACTIVE_SESSIONS[session_id]
        res = sess.rollback_turn(req.turn_number)
        return res

    # Offline session rollback
    try:
        result = rollback_session(WORKSPACE_ROOT, session_id, req.turn_number)
        result["sessionId"] = session_id
        return result
    except Exception as e:
        logger.error("Failed to rollback session %s: %s", session_id, e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/commands")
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


@router.get("/api/system/info")
async def api_get_system_info():
    """System information, murmurs, tools, and skills for dashboard banner."""
    return get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)


@router.get("/api/system/state")
async def api_get_system_state():
    """Live system state including memory metrics."""
    return {
        "memory": get_memory_metrics(WORKSPACE_ROOT),
    }


@router.get("/api/models")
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


@router.post("/api/models/select")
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


@router.get("/api/system/capabilities")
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


@router.post("/api/system/capabilities/toggle")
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


@router.post("/api/system/capabilities/toggle-all")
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
