# Citrine
# src/web/ws_handler.py
# Purpose: WebSocket endpoint and event loop bridging ReActAgent to frontend.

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

from pydantic import ValidationError

from src.core import config as citrine_config
from src.core.commands import COMMAND_REGISTRY, CommandScope
from src.core.probes import get_memory_metrics, get_system_info
from src.web.schemas import (
    WSAbortMessage,
    WSApprovalResponse,
    WSCommandAction,
    WSRollbackTurnMessage,
    WSSelectModelMessage,
    WSToggleAllSkillsMessage,
    WSToggleAllToolsMessage,
    WSToggleSkillMessage,
    WSToggleToolMessage,
    WSUserMessage,
    parse_client_message,
)
from src.web.security import is_allowed_origin
from src.web.session import WebSession
from src.web.session_store import CITRINE_INSTALL_DIR, WORKSPACE_ROOT
from src.web.state import ACTIVE_SESSIONS, session_unavailable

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
        All events defined in WebUIBridge (see src/web/bridge.py)
        Plus: {"type": "turn_complete"} when a turn finishes
              {"type": "error", "text": "..."} for protocol errors
    """
    origin = ws.headers.get("origin")
    if origin and not is_allowed_origin(origin):
        logger.warning(
            "Rejected WebSocket handshake from unauthorized origin: %s", origin
        )
        await ws.close(code=1008)
        return

    await ws.accept()
    logger.info("WebSocket connected (session_id=%s)", session_id or "<new>")

    if session_unavailable(session_id):
        await ws.close(code=1008)
        return
    if session_id and session_id in ACTIVE_SESSIONS:
        session = ACTIVE_SESSIONS[session_id]
        logger.info("WebSocket reconnected to existing active session: %s", session_id)
    else:
        session = WebSession(session_id=session_id or None)
        if session_unavailable(session.session_id):
            await ws.close(code=1008)
            return
        # Reserve before initialize yields: DELETE must see and await this writer.
        ACTIVE_SESSIONS[session.session_id] = session
        session._initialization_task = asyncio.create_task(session.initialize())

    sub_queue = None
    tasks: list[asyncio.Task] = []
    try:
        if session._initialization_task is not None:
            try:
                await asyncio.shield(session._initialization_task)
            except (
                WebSocketDisconnect,
                ClientDisconnected,
                ConnectionClosed,
                InvalidState,
            ):
                raise
            except Exception as e:
                logger.exception("Failed to initialize session")
                try:
                    await ws.send_json(
                        {"type": "error", "text": f"Session init failed: {e}"}
                    )
                finally:
                    await ws.close()
                return
        if session_unavailable(session.session_id):
            return
        sub_queue, snapshot = session.bridge.subscribe_with_snapshot()
        # No await between capture, busy state, and handshake construction.
        # Send the session ID, command list, memory state, and capability states back
        info = get_system_info(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        is_busy = bool(session._active_task and not session._active_task.done())
        limits = citrine_config.get_model_limits(session.llm.config)
        await ws.send_json({
            "type": "session_init",
            "session_id": session.session_id,
            "model": session.llm.config.get("citrine_model", "unknown"),
            "backend": session.llm.backend,
            "context_window": limits["context_window"],
            "max_output_tokens": limits["max_output_tokens"],
            "reasoning_effort": session.llm.config.get("reasoning_effort"),
            "commands": [
                {
                    "name": cmd.name,
                    "description": cmd.description,
                    "aliases": list(cmd.aliases),
                    "arg_spec": cmd.arg_spec,
                }
                for cmd in COMMAND_REGISTRY
                if cmd.applies_to(CommandScope.WEB)
            ],
            "memory": get_memory_metrics(WORKSPACE_ROOT),
            "tools": info.get("tools", []),
            "skills": info.get("skills", []),
            "disabled_tools": sorted(session.disabled_tools),
            "disabled_skills": sorted(session.disabled_skills),
            "is_busy": is_busy,
            **snapshot,
        })

        # Two concurrent tasks:
        # 1. _reader: reads JSON messages from the browser
        # 2. _drainer: forwards bridge events to the browser
        async def drain_events():
            """Continuously drain subscriber queue and forward events to client."""
            while True:
                try:
                    event = await sub_queue.get()
                    if event["seq"] > snapshot["seq"]:
                        await ws.send_json(event)
                except (
                    WebSocketDisconnect,
                    ClientDisconnected,
                    ConnectionClosed,
                    InvalidState,
                ):
                    raise
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.error("Error draining event: %s", e)
                    break

        async def read_messages():
            while True:
                data = await ws.receive_json()
                if session_unavailable(session.session_id):
                    return

                try:
                    msg = parse_client_message(data)
                except ValidationError as e:
                    logger.warning("Invalid WebSocket message from client: %s", e)
                    err_msg = e.errors()[0]["msg"] if e.errors() else str(e)
                    await ws.send_json({
                        "type": "error",
                        "text": f"Invalid message format: {err_msg}",
                    })
                    continue
                except Exception as e:
                    logger.warning("Malformed WebSocket message from client: %s", e)
                    await ws.send_json({
                        "type": "error",
                        "text": f"Malformed message: {e}",
                    })
                    continue

                if isinstance(msg, WSUserMessage):
                    content = msg.content.strip()
                    if not content:
                        continue

                    # Check for slash commands first
                    if content.startswith("/") and await session.handle_command(content):
                        continue

                    if session.is_busy:
                        session.bridge.warn("Agent is already running a turn.")
                        continue

                    async def _run_agent_turn(text_content: str) -> None:
                        try:
                            await session.submit_message(text_content)
                        except asyncio.CancelledError:
                            logger.info("Agent turn cancelled")
                        except Exception:
                            logger.exception("Agent turn failed")

                    def turn_finished(task: asyncio.Task) -> None:
                        if session._active_task is task:
                            session._active_task = None
                        session.release_if_idle()

                    session._active_task = asyncio.create_task(
                        _run_agent_turn(content)
                    )
                    session._active_task.add_done_callback(turn_finished)

                elif isinstance(msg, WSApprovalResponse):
                    tool_call_id = msg.tool_call_id
                    raw_decision = msg.decision
                    if isinstance(raw_decision, dict):
                        decision_payload = raw_decision
                    elif isinstance(raw_decision, str) and (
                        msg.modified_args or msg.reason
                    ):
                        decision_payload = {
                            "approved": raw_decision.strip().lower() == "approve",
                            "reason": msg.reason,
                            "modified_args": msg.modified_args,
                        }
                    else:
                        decision_payload = raw_decision
                    session.bridge.resolve_approval(tool_call_id, decision_payload)

                elif isinstance(msg, WSAbortMessage):
                    session.abort()

                elif isinstance(msg, WSRollbackTurnMessage):
                    await session.rollback_turn(msg.turn_number)

                elif isinstance(msg, WSCommandAction):
                    if not await session.handle_command(msg.command):
                        session.bridge.warn(f"Unknown command: {msg.command}")

                elif isinstance(msg, WSSelectModelMessage):
                    model_name = msg.model.strip()
                    backend_name = msg.backend.strip() if msg.backend else None
                    if model_name:
                        session.set_model(
                            model_name,
                            backend=backend_name,
                            reasoning_effort=msg.reasoning_effort,
                            reasoning_tokens=msg.reasoning_tokens,
                            context_window=msg.context_window,
                            max_output_tokens=msg.max_output_tokens,
                        )
                        limits = citrine_config.get_model_limits(session.llm.config)
                        await ws.send_json({
                            "type": "model_changed",
                            "model": model_name,
                            "backend": session.llm.backend,
                            "reasoning_effort": msg.reasoning_effort,
                            "context_window": limits["context_window"],
                            "max_output_tokens": limits["max_output_tokens"],
                        })

                elif isinstance(msg, WSToggleToolMessage):
                    session.toggle_tool(msg.name, msg.enabled)
                    await ws.send_json({
                        "type": "capabilities_updated",
                        "disabled_tools": sorted(session.disabled_tools),
                        "disabled_skills": sorted(session.disabled_skills),
                    })

                elif isinstance(msg, WSToggleAllToolsMessage):
                    session.toggle_all_tools(msg.enabled)
                    await ws.send_json({
                        "type": "capabilities_updated",
                        "disabled_tools": sorted(session.disabled_tools),
                        "disabled_skills": sorted(session.disabled_skills),
                    })

                elif isinstance(msg, WSToggleSkillMessage):
                    session.toggle_skill(msg.name, msg.enabled)
                    await ws.send_json({
                        "type": "capabilities_updated",
                        "disabled_tools": sorted(session.disabled_tools),
                        "disabled_skills": sorted(session.disabled_skills),
                    })

                elif isinstance(msg, WSToggleAllSkillsMessage):
                    session.toggle_all_skills(msg.enabled, msg.skills)
                    await ws.send_json({
                        "type": "capabilities_updated",
                        "disabled_tools": sorted(session.disabled_tools),
                        "disabled_skills": sorted(session.disabled_skills),
                    })

        tasks = [
            asyncio.create_task(read_messages()),
            asyncio.create_task(drain_events()),
            asyncio.create_task(session.closing_event.wait()),
        ]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if not task.cancelled():
                task.result()

    except (WebSocketDisconnect, ClientDisconnected, ConnectionClosed, InvalidState):
        logger.info("WebSocket disconnected (session=%s)", session.session_id)
    except asyncio.CancelledError:
        logger.info("WebSocket connection cancelled (session=%s)", session.session_id)
    except Exception as e:
        logger.error("WebSocket error: %s", e, exc_info=True)
    finally:
        try:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if session.is_closing:
                try:
                    await ws.send_json({"type": "session_closing"})
                finally:
                    await ws.close(code=1000)
        finally:
            # Transport failure must never strand a subscription or idle session.
            if sub_queue is not None:
                session.bridge.unsubscribe(sub_queue)
            initialization = session._initialization_task
            if initialization is not None and not initialization.done():
                initialization.add_done_callback(lambda _: session.release_if_idle())
            else:
                session.release_if_idle()
