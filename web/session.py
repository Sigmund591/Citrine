# Citrine v0.2.0
# web/session.py
# Purpose: Per-WebSocket session state — mirrors the runtime objects that
#          CitrineOS.__init__ + on_mount create, without any Textual dependency.
#

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.core.boot import setup_environment

setup_environment()

from src.kernel.kernel_adapter import KernelAdapter
from src.kernel.prompt_builder import PromptBuilder
from src.memory.memory_scribe import MemoryScribe
from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.core import config as citrine_config

from web.bridge import WebUIBridge

logger = logging.getLogger("citrine.web.session")

# Resolved once at import time — same as main.py's module-level constants.
CITRINE_INSTALL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = Path.cwd().resolve()


class WebSession:
    """Encapsulates all per-connection runtime state.

    Each browser tab that opens a WebSocket gets its own WebSession with
    independent KernelAdapter, MemoryScribe, SessionLog, and ReActAgent.
    This mirrors the TUI's single-session model but allows concurrency.
    """

    def __init__(self, session_id: Optional[str] = None) -> None:
        self.session_id = session_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        self.bridge = WebUIBridge()

        self.kernel = KernelAdapter()
        self.prompt_builder = PromptBuilder()
        self.session_log = SessionLog()
        self.turn_count = 1

        self.scribe: Optional[MemoryScribe] = None
        self.agent: Optional[ReActAgent] = None

        self._active_task: Optional[asyncio.Task] = None
        self._active_mode: str = "agent"

    async def initialize(self) -> None:
        """Async initialisation — must be called after __init__."""
        from src.tools.tool_executor import registry, ToolExecutor

        self.tool_executor = ToolExecutor(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        self.tool_registry = registry
        self.tool_registry.discover_builtin_tools()

        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        self.tool_executor.bind_session(self.session_id)

        self.agent = ReActAgent(
            self.kernel,
            self.bridge,
            self.scribe,
            tool_registry=self.tool_registry,
        )

        from src.core.workspace import WorkspaceManager

        workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        workspace_mgr.ensure_critical_system_files()
        workspace_mgr.generate_local_index()
        workspace_mgr.update_master_index()

        await self.tool_registry.initialize(workspace_root=WORKSPACE_ROOT)
        logger.info("WebSession %s initialized", self.session_id)

    async def submit_message(self, user_input: str) -> None:
        """Submit a user message and run the agent turn.

        This is the web equivalent of CitrineOS.on_history_input_submitted +
        run_orchestrator_turn, collapsed into a single async call (no OS
        thread needed — we're already in an asyncio task).
        """
        assert self.agent is not None, "Session not initialized"

        if self.session_log.events:
            self.turn_count += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.session_log.append("user", user_input, timestamp, self.turn_count)

        self.bridge.update_status(state="Working")

        try:
            await self.agent.execute_turn(
                session_log=self.session_log,
                prompt_builder=self.prompt_builder,
                turn_count=self.turn_count,
                workspace_root=WORKSPACE_ROOT,
                install_dir=CITRINE_INSTALL_DIR,
                active_mode=self._active_mode,
            )
        except asyncio.CancelledError:
            self.bridge.warn("Turn aborted by user.")
            raise
        except Exception as e:
            logger.error("Agent turn failed: %s", e, exc_info=True)
            self.bridge.error(f"System Error: {e}")
        finally:
            self.bridge.update_status(state="Idle")
            # Signal that the turn is fully complete so the drain loop can
            # flush any remaining events before waiting for the next message.
            self.bridge._put({"type": "turn_complete"})

    def abort(self) -> None:
        """Cancel the active agent task if one is running."""
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            self._active_task = None
            self.bridge.warn("Action aborted by user.")
            self.bridge.update_status(state="Idle")

    def handle_command(self, command: str) -> bool:
        """Handle slash commands server-side. Returns True if handled."""
        cmd = command.strip().lower().split(maxsplit=1)[0]

        if cmd in ("/clear", "/c"):
            self.session_log = SessionLog()
            self.turn_count = 1
            self.bridge.info("Cognitive timeline cleared.")
            return True

        if cmd in ("/agent",):
            self._active_mode = "agent"
            self.bridge.info("Mode: Agent — full agentic execution with tools.")
            return True

        if cmd in ("/chat",):
            self._active_mode = "chat"
            self.bridge.info("Mode: Conversational — direct response, no tools.")
            return True

        if cmd in ("/plan",):
            self._active_mode = "plan"
            self.bridge.info("Mode: Planning — produce a structured plan before acting.")
            return True

        return False

    async def shutdown(self) -> None:
        """Clean up session resources."""
        self.abort()
        try:
            if self.scribe and self.session_log.events:
                self.scribe.consolidate()
        except Exception as e:
            logger.error("Failed to consolidate session %s: %s", self.session_id, e)
        try:
            await self.tool_registry.shutdown()
        except Exception as e:
            logger.error("Failed to shutdown tool registry for %s: %s", self.session_id, e)
        logger.info("WebSession %s shut down", self.session_id)
