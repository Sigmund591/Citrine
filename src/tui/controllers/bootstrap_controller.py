# Citrine
# src/tui/controllers/bootstrap_controller.py
# Purpose: One-shot application startup sequence.
#          Extracted from CitrineOS.on_mount() so the 50+ line init block
#          doesn't obscure the app's real purpose: UI event routing.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from src.core.paths import INSTALL_DIR as CITRINE_INSTALL_DIR
from src.core.paths import WORKSPACE_ROOT
from src.core.workspace import initialize_workspace

if TYPE_CHECKING:
    from src.tui.app import CitrineOS

logger = logging.getLogger("citrine.bootstrap")


class BootstrapController:
    """Performs all eager initialization that must complete before the first
    user prompt: workspace setup, session creation, agent wiring, polling."""

    def __init__(self, app: CitrineOS):
        self.app = app

    async def bootstrap(self) -> None:
        """Run the full startup sequence. Call once from on_mount."""
        from src.agents.agent_loop import ReActAgent
        from src.agents.llm_adapter import LLMAdapter
        from src.agents.prompt_builder import PromptBuilder
        from src.memory.memory_scribe import MemoryScribe
        from src.tools.registry import registry
        from src.tools.workspace_context import WorkspaceContext

        app = self.app

        # ── Workspace & system files ──────────────────────────────────────────

        app.workspace_mgr = initialize_workspace(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

        # ── Idle tracking (shared with MurmurController) ───────────────────────

        import time

        app._last_activity_time = time.time()

        # ── Tool infrastructure (defer agent/lm until after scribe) ──────────────

        app.llm = LLMAdapter()
        app.prompt_builder = PromptBuilder()
        app.workspace_context = WorkspaceContext(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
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
            from src.core.paths import get_session_dir
            from src.memory.session_store import generate_session_id

            app.session_id = generate_session_id(
                is_taken=lambda s_id: get_session_dir(WORKSPACE_ROOT, s_id).exists(),
            )
            app.scribe = MemoryScribe(WORKSPACE_ROOT, app.session_id)
            await app.scribe.initialize()
            app.workspace_context.bind_session(app.session_id, app.scribe)

        # ── Agent ──────────────────────────────────────────────────────────────

        assert app.llm is not None
        assert app.scribe is not None
        assert app.tool_registry is not None

        app.agent = ReActAgent(
            app.llm,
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
