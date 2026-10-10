# Citrine
# src/web/api_router.py
# Purpose: REST API endpoints for sessions, commands, models, and capabilities.
#          Owns capability toggle fan-out across `ACTIVE_SESSIONS.values()`.

import asyncio
import logging
import re
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from src.core import config as citrine_config
from src.core.commands import COMMAND_REGISTRY, CommandScope
from src.core.probes import (
    get_memory_metrics,
    get_pulled_models,
    get_system_info,
)
from src.web import state
from src.web.schemas import (
    RollbackSessionRequest,
    SelectModelRequest,
    ToggleAllCapabilitiesRequest,
    ToggleCapabilityRequest,
)
from src.web.session_store import (
    CITRINE_INSTALL_DIR,
    WORKSPACE_ROOT,
    delete_session,
    list_sessions,
    load_session_history,
    rollback_session,
)
from src.web.state import ACTIVE_SESSIONS

logger = logging.getLogger("citrine.web.api_router")

__all__ = [
    "RollbackSessionRequest",
    "SelectModelRequest",
    "ToggleAllCapabilitiesRequest",
    "ToggleCapabilityRequest",
    "router",
]

router = APIRouter()


def _require_open(session_id: str | None = None) -> None:
    if state.SERVER_CLOSING:
        raise HTTPException(status_code=503, detail="Server is closing")
    if session_id is not None:
        closing = state.session_unavailable(session_id)
    else:
        closing = any(sess.is_closing for sess in ACTIVE_SESSIONS.values())
    if closing:
        raise HTTPException(status_code=409, detail="Session is closing or deleted")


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
    _require_open()
    new_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    if new_id in ACTIVE_SESSIONS or new_id in state.DELETED_SESSION_IDS:
        new_id = f"{new_id}_{uuid4().hex}"
    return {"sessionId": new_id}


@router.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    """Fence reconnects, await writers, then delete; survive request cancellation."""
    if state.SERVER_CLOSING:
        raise HTTPException(status_code=503, detail="Server is closing")
    if not re.fullmatch(r"[a-zA-Z0-9_\-]+", session_id):
        raise HTTPException(status_code=400, detail="Invalid session ID format")
    task = state.DELETION_TASKS.get(session_id)
    if task is None:
        active = ACTIVE_SESSIONS.get(session_id)
        state.DELETED_SESSION_IDS.add(session_id)
        if active:
            active.begin_close()

        async def finish_delete():
            try:
                if active:
                    await active.shutdown()
                deleted = delete_session(WORKSPACE_ROOT, session_id)
                if not deleted and not active:
                    raise HTTPException(status_code=404, detail="Session not found")
                if ACTIVE_SESSIONS.get(session_id) is active:
                    ACTIVE_SESSIONS.pop(session_id, None)
                return {"success": True, "sessionId": session_id}
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e

        task = asyncio.create_task(finish_delete())
        state.DELETION_TASKS[session_id] = task

        def delete_finished(done: asyncio.Task) -> None:
            state.DELETION_TASKS.pop(session_id, None)
            if not done.cancelled():
                done.exception()  # Retrieve errors even if the HTTP waiter left.

        task.add_done_callback(delete_finished)
    return await asyncio.shield(task)


@router.post("/api/sessions/{session_id}/rollback")
async def api_rollback_session(session_id: str, req: RollbackSessionRequest):
    """Rollback a session to a specific turn number, reverting workspace changes."""
    _require_open(session_id)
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
            "arg_spec": cmd.arg_spec,
        }
        for cmd in COMMAND_REGISTRY
        if cmd.applies_to(CommandScope.WEB)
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


def _target_session(session_id: str | None):
    """An omitted ID means defaults; an unknown ID must never fall back."""
    if session_id is None:
        return None
    _require_open(session_id)
    session = ACTIVE_SESSIONS.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Active session not found")
    return session


@router.get("/api/models")
async def api_get_models(session_id: str | None = None):
    """List models with either runtime defaults or the explicitly targeted model."""
    active_sess = _target_session(session_id)
    models = await get_pulled_models()
    sess_llm = active_sess.llm if active_sess else None
    current = citrine_config.get_active_model(sess_llm.config if sess_llm else None)
    active_backend = (
        sess_llm.backend
        if sess_llm and getattr(sess_llm, "backend", None)
        else citrine_config.get_active_backend(sess_llm.config if sess_llm else None, model=current)
    )
    current_effort = (
        sess_llm.config.get("reasoning_effort")
        if sess_llm
        else citrine_config.get("llm.reasoning_effort")
    )
    return {
        "models": models,
        "current_model": current,
        "active_backend": active_backend,
        "reasoning_effort": current_effort,
    }


@router.post("/api/models/select")
async def api_select_model(req: SelectModelRequest):
    """Switch one session, or update Home defaults for future sessions only."""
    _require_open(req.session_id)
    new_model = req.model.strip()
    if not new_model:
        raise HTTPException(status_code=400, detail="Model name cannot be empty")

    new_backend = req.backend.strip() if req.backend else None
    session = _target_session(req.session_id)
    if session is not None:
        session.set_model(
            new_model,
            backend=new_backend,
            reasoning_effort=req.reasoning_effort,
            reasoning_tokens=req.reasoning_tokens,
            context_window=req.context_window,
            max_output_tokens=req.max_output_tokens,
        )
        ctx_win = citrine_config.get_active_context_window(session.llm.config)
        max_out = citrine_config.get_active_max_output_tokens(session.llm.config)
    else:
        llm_cfg = citrine_config.raw().setdefault("llm", {})
        citrine_config.apply_model_selection(
            llm_cfg,
            model=new_model,
            backend=new_backend,
            reasoning_effort=req.reasoning_effort,
            reasoning_tokens=req.reasoning_tokens,
        )
        if req.context_window is not None:
            llm_cfg["context_window"] = req.context_window
        if req.max_output_tokens is not None:
            llm_cfg["max_output_tokens"] = req.max_output_tokens
        ctx_win = citrine_config.get_active_context_window(llm_cfg)
        max_out = citrine_config.get_active_max_output_tokens(llm_cfg)

    return {
        "status": "ok",
        "model": new_model,
        "backend": new_backend,
        "reasoning_effort": req.reasoning_effort,
        "context_window": ctx_win,
        "max_output_tokens": max_out,
    }


@router.post("/api/models/refresh")
async def api_refresh_models():
    """Force-refresh model discovery including OpenRouter catalog."""
    from src.core.openrouter_models import fetch_openrouter_models

    await fetch_openrouter_models(force=True, timeout=8.0)
    models = await get_pulled_models()
    return {"status": "ok", "count": len(models)}


@router.get("/api/system/capabilities")
async def api_get_capabilities(session_id: str | None = None):
    """Return Home defaults, or the explicitly targeted session's capabilities."""
    active_sess = _target_session(session_id)
    info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
    disabled_tools = sorted(active_sess.disabled_tools) if active_sess else info.get("disabled_tools", [])
    disabled_skills = sorted(active_sess.disabled_skills) if active_sess else info.get("disabled_skills", [])
    sess_llm = active_sess.llm if active_sess else None
    return {
        "tools": info.get("tools", []),
        "skills": info.get("skills", []),
        "disabled_tools": disabled_tools,
        "disabled_skills": disabled_skills,
        "model": sess_llm.config.get("citrine_model") if sess_llm else info.get("model"),
    }


@router.post("/api/system/capabilities/toggle")
async def api_toggle_capability(req: ToggleCapabilityRequest):
    """Toggle one session, or only the defaults inherited by future sessions."""
    _require_open(req.session_id)
    if req.kind not in ("tool", "skill"):
        raise HTTPException(status_code=400, detail="Kind must be 'tool' or 'skill'")

    session = _target_session(req.session_id)
    if session is not None:
        if req.kind == "tool":
            session.toggle_tool(req.name, req.enabled)
        elif req.kind == "skill":
            session.toggle_skill(req.name, req.enabled)
    else:
        from src.tools.registry import registry
        if req.kind == "tool":
            registry.set_tool_state(req.name, req.enabled)
        elif req.kind == "skill":
            registry.set_skill_state(req.name, req.enabled)
        if req.fanout:
            for active_sess in ACTIVE_SESSIONS.values():
                if req.kind == "tool":
                    active_sess.toggle_tool(req.name, req.enabled)
                elif req.kind == "skill":
                    active_sess.toggle_skill(req.name, req.enabled)

    return {"status": "ok", "kind": req.kind, "name": req.name, "enabled": req.enabled}


@router.post("/api/system/capabilities/toggle-all")
async def api_toggle_all_capabilities(req: ToggleAllCapabilitiesRequest):
    """Bulk-toggle one session or future-session defaults, without broadcasting unless fanout=True."""
    _require_open(req.session_id)
    kind = req.kind.rstrip("s")
    if kind not in ("tool", "skill"):
        raise HTTPException(status_code=400, detail="Kind must be 'tool'/'tools' or 'skill'/'skills'")

    session = _target_session(req.session_id)
    if session is not None:
        if kind == "tool":
            session.toggle_all_tools(req.enabled)
        elif kind == "skill":
            session.toggle_all_skills(req.enabled, req.items)
    else:
        from src.tools.registry import registry
        if kind == "tool":
            if req.enabled:
                registry.enable_all_tools()
            else:
                registry.disable_all_tools()
        elif kind == "skill":
            if req.enabled:
                registry.enable_all_skills()
            else:
                skills = req.items or get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR).get("skills", [])
                registry.disable_all_skills(skills)
        if req.fanout:
            for active_sess in ACTIVE_SESSIONS.values():
                if kind == "tool":
                    active_sess.toggle_all_tools(req.enabled)
                elif kind == "skill":
                    active_sess.toggle_all_skills(req.enabled, req.items)

    return {"status": "ok", "kind": req.kind, "enabled": req.enabled}
