# Citrine v0.5.0
# web/ws_handler.py
# Purpose: WebSocket endpoint and event loop bridging ReActAgent to the browser frontend.

import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

try:
    from uvicorn.protocols.utils import ClientDisconnected
except ImportError:
    ClientDisconnected = WebSocketDisconnect

try:
    from websockets.exceptions import ConnectionClosed, InvalidState
except ImportError:
    ConnectionClosed = WebSocketDisconnect
    InvalidState = WebSocketDisconnect

from src.core.commands import COMMAND_REGISTRY
from web.security import is_allowed_origin
from web.session import WebSession
from web.session_store import CITRINE_INSTALL_DIR, WORKSPACE_ROOT
from web.state import ACTIVE_SESSIONS
from web.system_telemetry import get_memory_metrics, get_system_info

logger = logging.getLogger("citrine.web.ws_handler")

__all__ = ["websocket_endpoint"]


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

    if session_id and session_id in ACTIVE_SESSIONS:
        session = ACTIVE_SESSIONS[session_id]
        logger.info("WebSocket reconnected to existing active session: %s", session_id)
    else:
        session = WebSession(session_id=session_id or None)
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

    sub_queue = session.bridge.subscribe()
    drainer: asyncio.Task | None = None

    try:
        # Send the session ID, command list, memory state, and capability states back
        info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        is_busy = bool(session._active_task and not session._active_task.done())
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
            "disabled_tools": sorted(session.disabled_tools),
            "disabled_skills": sorted(session.disabled_skills),
            "is_busy": is_busy,
        })
        if is_busy:
            await ws.send_json({"type": "status", "state": "Working"})

        # Two concurrent tasks:
        # 1. _reader: reads JSON messages from the browser
        # 2. _drainer: forwards bridge events to the browser
        async def drain_events():
            """Continuously drain the bridge subscriber queue and send events to the client."""
            while True:
                try:
                    event = await sub_queue.get()
                    await ws.send_json(event)
                except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
                    raise
                except asyncio.CancelledError:
                    break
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

                async def _run_agent_turn(msg: str) -> None:
                    try:
                        await session.submit_message(msg)
                    except asyncio.CancelledError:
                        logger.info("Agent turn cancelled")
                    except Exception as e:
                        logger.error("Agent turn failed: %s", e, exc_info=True)
                    finally:
                        session._active_task = None
                        if not session.bridge._subscribers:
                            ACTIVE_SESSIONS.pop(session.session_id, None)
                            logger.info("Active task finished with no subscribers; popped session %s", session.session_id)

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
                    "disabled_tools": sorted(session.disabled_tools),
                    "disabled_skills": sorted(session.disabled_skills),
                })

            elif msg_type == "toggle_all_tools":
                enabled = data.get("enabled", True)
                session.toggle_all_tools(enabled)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(session.disabled_tools),
                    "disabled_skills": sorted(session.disabled_skills),
                })

            elif msg_type == "toggle_skill":
                name = data.get("name", "")
                enabled = data.get("enabled", True)
                session.toggle_skill(name, enabled)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(session.disabled_tools),
                    "disabled_skills": sorted(session.disabled_skills),
                })

            elif msg_type == "toggle_all_skills":
                enabled = data.get("enabled", True)
                skills = data.get("skills", [])
                session.toggle_all_skills(enabled, skills)
                await ws.send_json({
                    "type": "capabilities_updated",
                    "disabled_tools": sorted(session.disabled_tools),
                    "disabled_skills": sorted(session.disabled_skills),
                })

            else:
                logger.warning("Unknown message type: %s", msg_type)

    except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
        logger.info("WebSocket disconnected (session=%s)", session.session_id)
    except Exception as e:
        logger.error("WebSocket error: %s", e, exc_info=True)
    finally:
        if drainer is not None:
            drainer.cancel()
            try:
                await drainer
            except asyncio.CancelledError:
                pass
        if sub_queue is not None:
            session.bridge.unsubscribe(sub_queue)

        if not session.is_busy and not session.bridge._subscribers:
            ACTIVE_SESSIONS.pop(session.session_id, None)
            logger.info("Session %s idle with no subscribers; popped from ACTIVE_SESSIONS", session.session_id)
        else:
            logger.info("WebSocket detached from session %s (session retained in memory, is_busy=%s)", session.session_id, session.is_busy)
