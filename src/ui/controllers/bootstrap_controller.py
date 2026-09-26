# Citrine v0.5.0
# src/ui/controllers/bootstrap_controller.py
# Purpose: One-shot application startup sequence.
#          Extracted from CitrineOS.on_mount() so the 50+ line init block
#          doesn't obscure the app's real purpose: UI event routing.

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from src.core.paths import INSTALL_DIR as CITRINE_INSTALL_DIR
from src.core.workspace import WorkspaceManager

if TYPE_CHECKING:
    from main import CitrineOS

logger = logging.getLogger("citrine.bootstrap")

WORKSPACE_ROOT = Path.cwd().resolve()


class BootstrapController:
    """Performs all eager initialization that must complete before the first
    user prompt: workspace setup, session creation, agent wiring, polling."""

    def __init__(self, app: CitrineOS):
        self.app = app
        self._workspace_mgr: WorkspaceManager | None = None

    async def bootstrap(self) -> None:
        """Run the full startup sequence. Call once from on_mount."""
        from src.agents.agent_loop import ReActAgent
        from src.kernel.kernel_adapter import KernelAdapter
        from src.kernel.prompt_builder import PromptBuilder
        from src.memory.memory_scribe import MemoryScribe
        from src.tools.tool_executor import ToolExecutor, registry

        app = self.app

        # ── Workspace & system files ──────────────────────────────────────────

        app.workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        app.workspace_mgr.ensure_critical_system_files()
        app.workspace_mgr.generate_local_index()
        app.workspace_mgr.update_master_index()

        # ── Idle tracking (shared with MurmurController) ───────────────────────

        import time

        app._last_activity_time = time.time()

        # ── Tool infrastructure (defer agent/lm until after scribe) ──────────────

        app.kernel = KernelAdapter()
        app.prompt_builder = PromptBuilder()
        app.tool_executor = ToolExecutor(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        app.tool_registry = registry
        app.tool_registry.discover_builtin_tools()

        # ── Prewarm markdown highlighters (async background worker) ───────────

        import asyncio

        from src.core.boot import prewarm_markdown_highlighters

        asyncio.create_task(asyncio.to_thread(prewarm_markdown_highlighters))

        # ── Session & scribe ──────────────────────────────────────────────────

        if hasattr(app, "sessions") and app.sessions:
            await app.sessions.create_new_session()
        else:
            from datetime import UTC, datetime

            app.session_id = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
            app.scribe = MemoryScribe(WORKSPACE_ROOT, app.session_id)
            await app.scribe.initialize()
            app.turns_folder = str(app.scribe.turns_dir)
            app.tool_executor.bind_session(app.session_id, app.scribe)

        # ── Agent ──────────────────────────────────────────────────────────────

        assert app.kernel is not None
        assert app.scribe is not None
        assert app.tool_registry is not None

        app.agent = ReActAgent(
            app.kernel,
            app.ui_bridge,
            app.scribe,
            tool_registry=app.tool_registry,
        )

        # ── Skill/tool registry init ────────────────────────────────────────────

        await app.tool_registry.initialize(workspace_root=WORKSPACE_ROOT)

        # ── Banner ─────────────────────────────────────────────────────────────

        app._mount_welcome_banner()

        # ── Focus prompt after CSS renders ─────────────────────────────────────

        app.set_timer(0.1, app._focus_prompt)

    async def teardown(self) -> None:
        """Graceful shutdown sequence. Call once from on_unmount."""
        app = self.app

        # 1. Consolidate session memory
        try:
            if app.scribe is not None and getattr(app.session_log, "events", None):
                app.scribe.consolidate()
        except Exception as e:
            logger.error(f"Failed to consolidate session on shutdown: {e}")

        # 2. Audio engines
        try:
            from src.audio.stt_engine import get_stt

            get_stt().shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown STT: {e}")

        try:
            from src.audio.tts_engine import tts

            tts.shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown TTS: {e}")

        # 3. Tool Registry
        if app.tool_registry:
            try:
                await app.tool_registry.shutdown()
            except Exception as e:
                logger.error(f"Failed to cleanly shutdown tool registry: {e}")

        # 4. Workspace index (must be last; agents may write during teardown)
        if app.workspace_mgr:
            try:
                app.workspace_mgr.update_master_index()
            except Exception as e:
                logger.warning(f"Failed to update master index on shutdown: {e}")
