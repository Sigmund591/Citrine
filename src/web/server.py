# Citrine
# src/web/server.py
# Purpose: FastAPI application orchestrator — mounts routes, security middleware, and
#          the WebSocket channel. Owns lifespan context and one-time workspace indexing (`state.WORKSPACE_INDEXED`).

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager

from src.core.boot import setup_environment
from src.web import WEB_DISABLED_NOTICE, is_web_available

if not is_web_available():
    if __name__ == "__main__":
        import sys

        print(WEB_DISABLED_NOTICE, file=sys.stderr)
        sys.exit(1)
    raise ImportError(WEB_DISABLED_NOTICE)

setup_environment(runtime="web")

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.audio.tts_engine import (
    _TTS_CACHE,
    _prewarm_tts,
    _tts_cache_get,
    _tts_cache_key,
    _tts_cache_put,
)
from src.core import config as citrine_config
from src.core.paths import INSTALL_DIR
from src.core.version import __version__
from src.web import state
from src.web.api_router import router as api_router
from src.web.audio_service import (
    router as audio_router,
)
from src.web.security import is_allowed_origin, validate_origin_middleware
from src.web.state import ACTIVE_SESSIONS, get_active_session
from src.web.ws_handler import websocket_endpoint

__all__ = [
    "ACTIVE_SESSIONS",
    "_TTS_CACHE",
    "_prewarm_tts",
    "_tts_cache_get",
    "_tts_cache_key",
    "_tts_cache_put",
    "app",
    "citrine_config",
    "get_active_session",
    "is_allowed_origin",
    "is_web_available",
    "main",
    "validate_origin_middleware",
    "WEB_DISABLED_NOTICE",
]


# Native audio threads (Kokoro / sounddevice) can ignore async cancellation and
# wedge `uvicorn --reload`; past this deadline the process is terminated outright.
SHUTDOWN_TIMEOUT_S = 5.0


def _force_exit() -> None:
    os._exit(0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.SERVER_CLOSING = False
    threading.Thread(target=_prewarm_tts, daemon=True, name="TTS_Prewarm").start()
    try:
        from src.core.workspace import WorkspaceManager
        from src.tools.registry import registry
        from src.web.session_store import CITRINE_INSTALL_DIR, WORKSPACE_ROOT

        workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        workspace_mgr.ensure_critical_system_files()
        workspace_mgr.generate_local_index()
        workspace_mgr.update_master_index()
        state.WORKSPACE_INDEXED = True

        registry.discover_builtin_tools()
        await registry.initialize(workspace_root=WORKSPACE_ROOT)
        yield
    finally:
        state.SERVER_CLOSING = True
        sessions = list(ACTIVE_SESSIONS.values())
        for session in sessions:
            session.begin_close()

        async def cleanup():
            from src.tools.registry import registry

            log = logging.getLogger(__name__)
            try:
                results = await asyncio.gather(
                    *(session.shutdown() for session in sessions),
                    *list(state.DELETION_TASKS.values()),
                    return_exceptions=True,
                )
                for result in results:
                    if isinstance(result, BaseException):
                        log.error("Web shutdown cleanup failed: %s", result)
            finally:
                ACTIVE_SESSIONS.clear()
                await registry.shutdown()

        async def bounded_cleanup():
            try:
                await asyncio.wait_for(cleanup(), timeout=SHUTDOWN_TIMEOUT_S)
            except TimeoutError:
                logging.getLogger(__name__).error(
                    "Web shutdown exceeded %.1fs; forcing exit to release native threads",
                    SHUTDOWN_TIMEOUT_S,
                )
                _force_exit()

        task = asyncio.create_task(bounded_cleanup())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise


app = FastAPI(title="Citrine Web UI", version=__version__, lifespan=lifespan)


# ── Middleware & Routers ──────────────────────────────────────────────────

@app.middleware("http")
async def origin_middleware(request: Request, call_next):
    return await validate_origin_middleware(request, call_next)


app.include_router(api_router)
app.include_router(audio_router)


@app.websocket("/ws")
async def ws_route(ws: WebSocket, session_id: str = ""):
    await websocket_endpoint(ws, session_id=session_id)


# ── Static file serving ──────────────────────────────────────────────────

FRONTEND_DIST = INSTALL_DIR / "src" / "web" / "frontend" / "dist"


@app.get("/")
async def serve_spa():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return {"error": "Frontend not built. Run: cd src/web/frontend && npm run build"}


if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


# ── Entry point ──────────────────────────────────────────────────────────

def main():
    """Run the web server. Usage: PYTHONPATH=. python -m src.web.server"""
    if not is_web_available():
        import sys

        print(WEB_DISABLED_NOTICE, file=sys.stderr)
        sys.exit(1)
    uvicorn.run(
        "src.web.server:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
