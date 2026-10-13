# Citrine
# src/web/session.py
# Purpose: Per-WebSocket session state — mirrors the runtime objects that
#          CitrineOS.__init__ + on_mount create, without any Textual dependency.
#
# Disk-level session persistence lives in src/web/session_store.py.
# This file contains only the stateful WebSession class.
#

import asyncio
import logging
from copy import deepcopy
from datetime import datetime
from typing import Any

from src.core.boot import setup_environment

setup_environment(runtime="web")

from src.agents.agent_loop import ReActAgent
from src.agents.llm_adapter import LLMAdapter
from src.agents.prompt_builder import PromptBuilder
from src.agents.session_log import SessionLog
from src.core import config as citrine_config
from src.core.checkpoint import checkpoint_mgr
from src.core.commands import (
    SUPPORTED_MODES,
    CommandAction,
    CommandScope,
    get_help_text,
    resolve_command,
)
from src.core.paths import get_session_dir
from src.core.probes import get_memory_metrics, get_system_info
from src.memory.memory_scribe import MemoryScribe
from src.memory.session_store import load_session_log
from src.web.bridge import WebUIBridge
from src.web.session_store import (
    CITRINE_INSTALL_DIR,
    WORKSPACE_ROOT,
    generate_session_id,
    rollback_session,
)

logger = logging.getLogger("citrine.web.session")

__all__ = ["WebSession"]


class WebSession:
    """Encapsulates all per-connection runtime state.

    Each browser tab that opens a WebSocket gets its own WebSession with
    independent LLMAdapter, MemoryScribe, SessionLog, and ReActAgent.
    This mirrors the TUI's single-session model but allows concurrency.
    """

    def __init__(self, session_id: str | None = None) -> None:
        self.session_id = session_id or generate_session_id()
        self.bridge = WebUIBridge()

        self.llm = LLMAdapter()
        # LLMAdapter aliases the singleton for TUI compatibility. Web sessions
        # snapshot the entire tree so backend options cannot leak across tabs.
        self.llm.full_config = deepcopy(citrine_config.raw())
        self.llm.config = self.llm.full_config.setdefault("llm", {})
        self.prompt_builder = PromptBuilder()
        self.session_log = SessionLog()
        self.turn_count = 1

        self.scribe: MemoryScribe | None = None
        self.agent: ReActAgent | None = None

        self._active_task: asyncio.Task | None = None
        self._initialization_task: asyncio.Task | None = None
        self._shutdown_task: asyncio.Task | None = None
        self.closing_event = asyncio.Event()
        self._active_mode: str = "agent"

        # Home controls seed new sessions; existing runtimes own their toggles.
        # Definitions/providers are shared, but discoveries and toggles are not.
        from src.tools.registry import registry as _global_registry
        _global_registry.discover_builtin_tools()
        self.tool_registry = _global_registry.fork_session()
        self.disabled_tools: set[str] = set(self.tool_registry.disabled_tools)
        self.disabled_skills: set[str] = set(self.tool_registry.disabled_skills)

    def persist_presentation(self) -> None:
        """Checkpoint derived UI state; SessionLog remains the canonical history."""
        from src.web.session_store import save_presentation_snapshot

        if self.scribe and self.scribe.session_dir.exists():
            save_presentation_snapshot(
                self.scribe.session_dir.parent.parent.parent, self.session_id,
                self.session_log, self.bridge.snapshot(),
            )

    def release_if_idle(self) -> None:
        """Persist before releasing a detached runtime, never an active writer."""
        from src.web.state import ACTIVE_SESSIONS, discard_idle_session

        if self.is_closing or self.is_busy or self.bridge._subscribers:
            return
        if ACTIVE_SESSIONS.get(self.session_id) is not self:
            return
        self.persist_presentation()
        discard_idle_session(self)

    @property
    def session_dir(self):
        """Workspace identity used by SessionStore for registry-backed queries."""
        return self.scribe.session_dir if self.scribe else get_session_dir(WORKSPACE_ROOT, self.session_id)

    @property
    def is_busy(self) -> bool:
        """True if an agent turn is currently executing."""
        return bool(self._active_task and not self._active_task.done())

    async def initialize(self) -> None:
        """Async initialisation — must be called after __init__."""
        from src.tools.workspace_context import WorkspaceContext, get_executor

        try:
            self.workspace_context = get_executor()
        except RuntimeError:
            self.workspace_context = WorkspaceContext(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        # If this is an existing session on disk, load its chat history
        loaded_log = load_session_log(WORKSPACE_ROOT, self.session_id)
        if loaded_log is not None:
            self.session_log = loaded_log
            if self.session_log.events:
                self.turn_count = self.session_log.events[-1].turn
                logger.info(
                    "Loaded %d events from disk for session %s (turn %d)",
                    len(self.session_log.events),
                    self.session_id,
                    self.turn_count,
                )

        from src.web.session_store import load_presentation_snapshot

        self.bridge.seed(
            self.session_log.events,
            load_presentation_snapshot(WORKSPACE_ROOT, self.session_id, self.session_log),
        )

        self.agent = ReActAgent(
            self.llm,
            self.bridge,
            self.scribe,
            tool_registry=self.tool_registry,
            enable_tts=False,
        )

        from src.web import state

        if not getattr(state, "WORKSPACE_INDEXED", False):
            from src.core.workspace import WorkspaceManager

            workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
            workspace_mgr.ensure_critical_system_files()
            workspace_mgr.generate_local_index()
            workspace_mgr.update_master_index()
            state.WORKSPACE_INDEXED = True

        logger.info("WebSession %s initialized", self.session_id)

    async def submit_message(self, user_input: str) -> None:
        """Scope the entire turn, including setup, workers, and finalization."""
        from src.tools.registry import registry_scope
        from src.tools.workspace_context import session_scope

        with registry_scope(self.tool_registry), session_scope(self.session_id, self.scribe):
            await self._submit_message_scoped(user_input)

    async def _submit_message_scoped(self, user_input: str) -> None:
        """Submit a user message and run the agent turn within session context."""
        if self.is_closing:
            raise RuntimeError("Session is closing")
        assert self.agent is not None, "Session not initialized"

        if self.session_log.events:
            self.turn_count += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.session_log.append("user", user_input, timestamp, self.turn_count)

        # Eagerly cache title for immediate sidebar discovery from first user prompt
        prompt_text = " ".join(user_input.strip().split())
        if prompt_text and prompt_text.lower() != "chat":
            clean_title = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
            from src.web.session_store import _SESSION_TITLE_CACHE
            if self.session_id not in _SESSION_TITLE_CACHE or _SESSION_TITLE_CACHE[self.session_id] == self.session_id:
                _SESSION_TITLE_CACHE[self.session_id] = clean_title

        # Ensure session and turns directories exist on disk immediately
        if self.scribe:
            try:
                self.scribe.session_dir.mkdir(parents=True, exist_ok=True)
                self.scribe.turns_dir.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                logger.debug("Could not eagerly create session dirs: %s", e)

        self.bridge.update_status(state="Working")
        self.bridge._put({"type": "user_message", "turn_number": self.turn_count, "content": user_input})
        self.tool_registry.disabled_tools = set(self.disabled_tools)

        # Capture working-tree snapshot before agent turn execution
        checkpoint_mgr.create_checkpoint(WORKSPACE_ROOT, self.session_id, self.turn_count)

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
            self.bridge.warn("Action aborted by user.")
            raise
        except Exception as e:
            logger.error("Agent turn failed: %s", e, exc_info=True)
            self.bridge.error(f"System Error: {e}")
        finally:
            self.bridge.update_status(state="Idle", memory=get_memory_metrics(WORKSPACE_ROOT))
            self.bridge._put({"type": "turn_complete"})
            self.persist_presentation()

    def rollback_turn(self, target_turn: int) -> dict[str, Any]:
        """Rollback workspace modifications made during and after target_turn.

        Delegates to session_store.rollback_session() for the unified rollback
        implementation, then broadcasts the result to the WebSocket client.
        """
        self.abort()

        result = rollback_session(WORKSPACE_ROOT, self.session_id, target_turn, active_session=self)

        # Broadcast turn_rollback event to the WebSocket client
        self.bridge._put({
            "type": "turn_rollback",
            "target_turn": target_turn,
            "turns": result["turns"],
            "reverted_files": result["reverted_files"],
        })
        self.bridge.update_status(memory=get_memory_metrics(WORKSPACE_ROOT))
        self.persist_presentation()

        logger.info(
            "WebSession %s rolled back to turn %d (%d files reverted, %d turns remain)",
            self.session_id,
            target_turn,
            len(result["reverted_files"]),
            len(result["turns"]),
        )

        return result

    def abort(self) -> None:
        """Request cancellation once; retain ownership through finalization."""
        task = self._active_task
        if task and not task.done() and not task.cancelling():
            task.cancel()

    @property
    def is_closing(self) -> bool:
        return self.closing_event.is_set()

    def begin_close(self) -> None:
        """Synchronously fence submissions before any cleanup can yield."""
        self.closing_event.set()

    def handle_command(self, command: str) -> bool:
        """Handle slash commands server-side via canonical action dispatch. Returns True if handled."""
        resolved = resolve_command(command, scope=CommandScope.WEB)
        if not resolved:
            return False

        if resolved.action == CommandAction.CLEAR:
            self.session_log = SessionLog()
            self.turn_count = 1
            if self.scribe:
                if hasattr(self.scribe, "clear_scratchpad") and callable(self.scribe.clear_scratchpad):
                    self.scribe.clear_scratchpad()
                from src.memory.paths import get_scratchpad_path

                sp_path = get_scratchpad_path(self.scribe)
                if sp_path and sp_path.exists():
                    try:
                        sp_path.write_text("", encoding="utf-8")
                    except OSError:
                        pass
            self.bridge.clear_timeline()
            self.bridge.info("Cognitive timeline cleared.")
            return True

        if resolved.action == CommandAction.UNDO:
            parts = resolved.args.split()
            if parts and parts[0].isdigit():
                target = int(parts[0])
            else:
                target = self.turn_count
                if self.session_log.events:
                    target = max((e.turn for e in self.session_log.events), default=1)
            res = self.rollback_turn(target)
            rev_count = len(res.get("reverted_files", []))
            self.bridge.info(f"Rolled back turn {target} ({rev_count} files reverted).")
            return True

        if resolved.action == CommandAction.MODE_SWITCH:
            mode = (resolved.action_arg or resolved.args).strip().lower()
            if mode == "agent":
                self._active_mode = "agent"
                self.bridge.info("Mode: Agent — full agentic execution with tools.")
                return True
            if mode == "chat":
                self._active_mode = "chat"
                self.bridge.info("Mode: Conversational — direct response, no tools.")
                return True
            if mode == "plan":
                self._active_mode = "plan"
                self.bridge.info("Mode: Planning — produce a structured plan before acting.")
                return True
            self.bridge.warn(f"Unknown mode: {mode}. Supported modes: {', '.join(SUPPORTED_MODES)}.")
            return True

        if resolved.action == CommandAction.SIDEBAR_TOGGLE:
            self.bridge.toggle_sidebar()
            return True

        if resolved.action == CommandAction.CONSOLIDATE:
            try:
                if self.scribe is not None:
                    self.scribe.rebuild_index()
                    self.bridge.update_status(memory=get_memory_metrics(WORKSPACE_ROOT))
                    self.bridge.info("Memory index (MEMORY.md) consolidated.")
                else:
                    self.bridge.warn("Memory scribe unavailable.")
            except Exception as e:
                logger.error("Failed to consolidate memory index: %s", e)
                self.bridge.error(f"Consolidation failed: {e}")
            return True

        if resolved.action == CommandAction.HELP:
            self.bridge.info(get_help_text(scope=CommandScope.WEB))
            return True

        return False

    def set_model(
        self,
        model_name: str,
        backend: str | None = None,
        reasoning_effort: str | None = None,
        reasoning_tokens: int | None = None,
        context_window: int | None = None,
        max_output_tokens: int | None = None,
    ) -> None:
        """Switch model/backend and reasoning parameters in this session's private LLM configuration."""
        from src.core.config import apply_model_selection

        apply_model_selection(
            self.llm.config,
            model=model_name,
            backend=backend,
            reasoning_effort=reasoning_effort,
            reasoning_tokens=reasoning_tokens,
        )
        if context_window is not None:
            self.llm.config["context_window"] = context_window
            if self.agent:
                self.agent.context_window = context_window
        if max_output_tokens is not None:
            self.llm.config["max_output_tokens"] = max_output_tokens
            if self.agent:
                self.agent.max_output_tokens = max_output_tokens

        resolved_backend = self.llm.config.get("backend") or self.llm.backend
        if resolved_backend:
            self.llm.set_backend(resolved_backend)

        if self.agent:
            if hasattr(self.agent, "set_model"):
                self.agent.set_model(model_name)
            else:
                self.agent.citrine_model = model_name
                if hasattr(self.agent, "stream_handler"):
                    self.agent.stream_handler.citrine_model = model_name
                if hasattr(self.agent, "dispatcher"):
                    self.agent.dispatcher.citrine_model = model_name

        logger.info(
            "WebSession %s switched model to %s (backend: %s, reasoning_effort: %s)",
            self.session_id,
            model_name,
            self.llm.backend,
            self.llm.config.get("reasoning_effort"),
        )

    def toggle_tool(self, name: str, enabled: bool) -> None:
        """Enable or disable a specific tool for this session."""
        if name == "final_answer":
            return
        if enabled:
            self.disabled_tools.discard(name)
            self.tool_registry.enable_tool(name)
        else:
            self.disabled_tools.add(name)
            self.tool_registry.disable_tool(name)

    def toggle_all_tools(self, enabled: bool) -> None:
        """Enable or disable all tools (preserving final_answer)."""
        if enabled:
            self.disabled_tools.clear()
            self.tool_registry.enable_all_tools()
        else:
            all_tools = {t for t in self.tool_registry.unlocked_tools if t != "final_answer"}
            self.disabled_tools = set(all_tools)
            self.tool_registry.disable_all_tools()

    def toggle_skill(self, name: str, enabled: bool) -> None:
        """Enable or disable a skill for this session."""
        if enabled:
            self.disabled_skills.discard(name)
            self.tool_registry.enable_skill(name)
            self._unlock_skill_tools(name)
        else:
            self.disabled_skills.add(name)
            self.tool_registry.disable_skill(name)

    def toggle_all_skills(self, enabled: bool, all_skills: list[str] | None = None) -> None:
        """Enable or disable all skills in bulk."""
        if enabled:
            self.disabled_skills.clear()
            self.tool_registry.enable_all_skills()
            if all_skills:
                for s in all_skills:
                    self._unlock_skill_tools(s)
        else:
            if all_skills:
                self.disabled_skills = set(all_skills)
            else:
                info = get_system_info()
                self.disabled_skills = set(info.get("skills", []))
            self.tool_registry.disable_all_skills(list(self.disabled_skills))

    def _unlock_skill_tools(self, skill_name: str) -> None:
        """Auto-unlock tools defined in a skill's allowed-tools without requiring an agent turn."""
        try:
            from src.core.workspace_manifest import get_skill_allowed_tools

            tools_list = get_skill_allowed_tools(
                skill_name, WORKSPACE_ROOT, CITRINE_INSTALL_DIR
            )
            for t in tools_list:
                self.tool_registry.unlock_tool(t.strip())
                self.disabled_tools.discard(t.strip())
        except Exception as e:
            logger.debug("Could not auto-unlock tools for skill %s: %s", skill_name, e)

    async def shutdown(self) -> None:
        """Await shared cleanup without letting a cancelled waiter interrupt it."""
        self.begin_close()
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(self._finalize_shutdown())
        await asyncio.shield(self._shutdown_task)

    async def _finalize_shutdown(self) -> None:
        # Initialization can create session files too. Finish it before deletion.
        initialization = self._initialization_task
        if initialization is not None:
            await asyncio.gather(initialization, return_exceptions=True)
        task = self._active_task
        self.abort()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
            if self._active_task is task:
                self._active_task = None
        try:
            self.persist_presentation()
        except Exception:
            logger.exception("Failed to persist presentation for %s", self.session_id)
        try:
            if self.scribe and self.session_log.events:
                self.scribe.consolidate()
        except Exception:
            logger.exception("Failed to consolidate session %s", self.session_id)
        # Shared tool/MCP providers belong to the server lifespan, not a tab.
        logger.info("WebSession %s shut down", self.session_id)
