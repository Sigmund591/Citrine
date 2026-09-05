# Citrine v0.2.0
# web/server.py
# Purpose: FastAPI application — WebSocket endpoint that bridges the
#          ReActAgent to a browser-based frontend via JSON events.
#

import asyncio
import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from web.session import WebSession

logger = logging.getLogger("citrine.web.server")

app = FastAPI(title="Citrine Web UI", version="0.2.0")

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
    except Exception as e:
        logger.error("Failed to initialize session: %s", e, exc_info=True)
        await ws.send_json({"type": "error", "text": f"Session init failed: {e}"})
        await ws.close()
        return

    # Send the session ID back so the client knows which session it's in
    await ws.send_json({
        "type": "session_init",
        "session_id": session.session_id,
        "model": session.kernel.config.get("citrine_model", "unknown"),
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

            else:
                logger.warning("Unknown message type: %s", msg_type)

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected (session=%s)", session.session_id)
    except Exception as e:
        logger.error("WebSocket error: %s", e, exc_info=True)
    finally:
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
