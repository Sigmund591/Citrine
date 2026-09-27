# Citrine v0.5.0
# web/session.py
# Purpose: Per-WebSocket session state — mirrors the runtime objects that
#          CitrineOS.__init__ + on_mount create, without any Textual dependency.
#
# Disk-level session persistence lives in web/session_store.py.
# This file contains only the stateful WebSession class.
#

import asyncio
import logging
from datetime import datetime
from typing import Any

from src.core.boot import setup_environment

setup_environment()

from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.core import config as citrine_config
from src.core.checkpoint import checkpoint_mgr
from src.kernel.kernel_adapter import KernelAdapter
from src.kernel.prompt_builder import PromptBuilder
from src.memory.memory_scribe import MemoryScribe
from web.bridge import WebUIBridge
from web.session_store import CITRINE_INSTALL_DIR, WORKSPACE_ROOT, rollback_session
from web.system_telemetry import get_system_info

logger = logging.getLogger("citrine.web.session")

__all__ = ["WebSession"]


class WebSession:
    """Encapsulates all per-connection runtime state.

    Each browser tab that opens a WebSocket gets its own WebSession with
    independent KernelAdapter, MemoryScribe, SessionLog, and ReActAgent.
    This mirrors the TUI's single-session model but allows concurrency.
    """

    def __init__(self, session_id: str | None = None) -> None:
        self.session_id = session_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        self.bridge = WebUIBridge()

        self.kernel = KernelAdapter()
        self.prompt_builder = PromptBuilder()
        self.session_log = SessionLog()
        self.turn_count = 1

        self.scribe: MemoryScribe | None = None
        self.agent: ReActAgent | None = None

        self._active_task: asyncio.Task | None = None
        self._active_mode: str = "agent"

        # Session capability overrides — seed from global registry state so that
        # toggles survive page reloads / WebSocket reconnections.
        from src.tools.tool_executor import registry as _global_registry
        _global_registry.discover_builtin_tools()
        self.tool_registry = _global_registry
        self.disabled_tools: set[str] = set(_global_registry.disabled_tools)
        self.disabled_skills: set[str] = set(_global_registry.disabled_skills)

    @property
    def is_busy(self) -> bool:
        """True if an agent turn is currently executing."""
        return bool(self._active_task and not self._active_task.done())

    async def initialize(self) -> None:
        """Async initialisation — must be called after __init__."""
        from src.tools.tool_executor import ToolExecutor, get_executor, registry

        try:
            self.tool_executor = get_executor()
        except RuntimeError:
            self.tool_executor = ToolExecutor(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        self.tool_registry = registry
        self.tool_registry.discover_builtin_tools()

        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        # If this is an existing session on disk, load its chat history
        if self.scribe.turns_dir.exists():
            turns = sorted(list(self.scribe.turns_dir.glob("turn_*")))
            for turn_dir in reversed(turns):
                history_file = turn_dir / "chat_history.json"
                if history_file.exists():
                    try:
                        self.session_log = SessionLog.from_disk(history_file)
                        if self.session_log.events:
                            self.turn_count = self.session_log.events[-1].turn
                            logger.info(
                                "Loaded %d events from disk for session %s (turn %d)",
                                len(self.session_log.events),
                                self.session_id,
                                self.turn_count,
                            )
                        break
                    except Exception as e:
                        logger.error("Failed to load chat_history.json for session %s: %s", self.session_id, e)

        self.tool_executor.bind_session(self.session_id, self.scribe)

        self.agent = ReActAgent(
            self.kernel,
            self.bridge,
            self.scribe,
            tool_registry=self.tool_registry,
            enable_tts=False,
        )

        from src.core.workspace import WorkspaceManager

        workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        workspace_mgr.ensure_critical_system_files()
        workspace_mgr.generate_local_index()
        workspace_mgr.update_master_index()

        await self.tool_registry.initialize(workspace_root=WORKSPACE_ROOT)
        logger.info("WebSession %s initialized", self.session_id)

    async def submit_message(self, user_input: str) -> None:
        """Submit a user message and run the agent turn."""
        assert self.agent is not None, "Session not initialized"

        if self.session_log.events:
            self.turn_count += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.session_log.append("user", user_input, timestamp, self.turn_count)

        # Eagerly cache title for immediate sidebar discovery from first user prompt
        prompt_text = " ".join(user_input.strip().split())
        if prompt_text and prompt_text.lower() != "chat":
            clean_title = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
            from web.session_store import _SESSION_TITLE_CACHE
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
            self.bridge.update_status(state="Idle")
            self.bridge._put({"type": "turn_complete"})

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

        logger.info(
            "WebSession %s rolled back to turn %d (%d files reverted, %d turns remain)",
            self.session_id,
            target_turn,
            len(result["reverted_files"]),
            len(result["turns"]),
        )

        return result

    def abort(self) -> None:
        """Cancel the active agent task if one is running."""
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            self._active_task = None

    def handle_command(self, command: str) -> bool:
        """Handle slash commands server-side. Returns True if handled."""
        cmd = command.strip().lower().split(maxsplit=1)[0]

        if cmd in ("/clear", "/c", "/cls"):
            self.session_log = SessionLog()
            self.turn_count = 1
            if self.scribe:
                try:
                    wm_file = self.scribe.session_dir / "working_memory.md"
                    if wm_file.exists():
                        wm_file.write_text("", encoding="utf-8")
                except Exception:
                    pass
            self.bridge.clear_timeline()
            self.bridge.info("Cognitive timeline cleared.")
            return True

        if cmd in ("/undo", "/u"):
            parts = command.strip().split()
            if len(parts) > 1 and parts[1].isdigit():
                target = int(parts[1])
            else:
                target = self.turn_count
                if self.session_log.events:
                    target = max((e.turn for e in self.session_log.events), default=1)
            res = self.rollback_turn(target)
            rev_count = len(res.get("reverted_files", []))
            self.bridge.info(f"Rolled back turn {target} ({rev_count} files reverted).")
            return True

        if cmd in ("/agent", "/a"):
            self._active_mode = "agent"
            self.bridge.info("Mode: Agent — full agentic execution with tools.")
            return True

        if cmd in ("/chat",):
            self._active_mode = "chat"
            self.bridge.info("Mode: Conversational — direct response, no tools.")
            return True

        if cmd in ("/plan", "/p"):
            self._active_mode = "plan"
            self.bridge.info("Mode: Planning — produce a structured plan before acting.")
            return True

        if cmd in ("/sidebar", "/sb"):
            self.bridge.toggle_sidebar()
            return True

        if cmd in ("/consolidate", "/cons"):
            try:
                if self.scribe is not None:
                    self.scribe.rebuild_index()
                    self.bridge.info("Memory index (MEMORY.md) consolidated.")
                else:
                    self.bridge.warn("Memory scribe unavailable.")
            except Exception as e:
                logger.error("Failed to consolidate memory index: %s", e)
                self.bridge.error(f"Consolidation failed: {e}")
            return True

        if cmd in ("/help", "/h", "/?"):
            help_text = (
                "Available Slash Commands:\n"
                "  /agent (or /a) - Switch to full agentic mode with tools\n"
                "  /chat - Switch to conversational mode without tools\n"
                "  /plan (or /p) - Switch to planning mode\n"
                "  /undo (or /u) [turn] - Rollback turn and restore workspace\n"
                "  /clear (or /c) - Clear timeline & turn counter\n"
                "  /sidebar (or /sb) - Toggle sessions sidebar\n"
                "  /consolidate (or /cons) - Rebuild MEMORY.md index from memory folders\n"
                "  /help (or /h, /?) - Show this command reference"
            )
            self.bridge.info(help_text)
            return True

        return False

    def set_model(self, model_name: str, backend: str | None = None) -> None:
        """Switch active model and optionally backend for this session and update kernel configuration."""
        if not backend:
            backends_cfg = citrine_config.get("kernel.backends", {})
            if isinstance(backends_cfg, dict):
                for b_name, b_info in backends_cfg.items():
                    if isinstance(b_info, dict) and model_name in b_info.get("models", []):
                        backend = b_name
                        break

        if backend:
            self.kernel.set_backend(backend)

        self.kernel.config["citrine_model"] = model_name
        if self.agent:
            self.agent.citrine_model = model_name
            if hasattr(self.agent, "stream_handler"):
                self.agent.stream_handler.citrine_model = model_name
        kernel_cfg = citrine_config.raw().get("kernel")
        if isinstance(kernel_cfg, dict):
            kernel_cfg["citrine_model"] = model_name
            if backend:
                kernel_cfg["backend"] = backend
                kernel_cfg["active_backend"] = backend
        logger.info(
            "WebSession %s switched model to %s (backend: %s)",
            self.session_id,
            model_name,
            backend or self.kernel.backend,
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
            from src.tools.builtin.search_ops import _read_skills_manifest
            manifest = _read_skills_manifest()
            if isinstance(manifest, list):
                for s in manifest:
                    if str(s.get("name", "")).lower() == skill_name.lower():
                        rel_path = s.get("path", "")
                        if rel_path:
                            skill_file = CITRINE_INSTALL_DIR / "skills" / rel_path
                            if skill_file.exists():
                                content = skill_file.read_text(encoding="utf-8")
                                from src.core import workspace_manifest
                                tools_list = workspace_manifest.parse_skill_allowed_tools(content)
                                for t in tools_list:
                                    self.tool_registry.unlock_tool(t.strip())
                                    self.disabled_tools.discard(t.strip())
        except Exception as e:
            logger.debug("Could not auto-unlock tools for skill %s: %s", skill_name, e)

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
