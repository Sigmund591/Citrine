# Citrine v0.3.0
# main.py
# Purpose: Textual TUI entry point — thin orchestration layer.
#
# Self-contained features (50+ lines) live in mixins under src/ui/mixins/.

from pathlib import Path
from typing import Any
from datetime import datetime
from collections import deque
import logging
import os

from src.core.boot import setup_environment

setup_environment()

from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.containers import Horizontal, VerticalScroll, Vertical  # noqa: E402
from textual.widgets import Footer, TextArea, Button, Label  # noqa: E402
from textual import work  # noqa: E402

import time  # noqa: E402
from rich import box  # noqa: E402
from rich.table import Table  # noqa: E402
from src.ui import theme  # noqa: E402

from src.audio.tts_engine import tts  # noqa: E402
from src.kernel.kernel_adapter import KernelAdapter  # noqa: E402
from src.memory.memory_scribe import MemoryScribe  # noqa: E402
from src.kernel.prompt_builder import PromptBuilder  # noqa: E402
from src.agents.session_log import SessionLog  # noqa: E402
from src.agents.agent_loop import ReActAgent  # noqa: E402
from src.ui.widgets.agent_panel import AgentStatePanel  # noqa: E402
from src.ui.widgets.history_input import HistoryInput  # noqa: E402
from src.ui.widgets.status_bar import StatusBar  # noqa: E402
from src.ui.widgets.banner import create_banner_widget  # noqa: E402
from src.ui.bridge import UIBridgeMixin  # noqa: E402
from src.ui.mixins.message_handlers_mixin import MessageHandlersMixin  # noqa: E402
from src.ui.controllers import (  # noqa: E402
    SessionController,
    MemoryStatusController,
    MurmurController,
    STTController,
)
from src.ui.widgets.slash_hints import SlashHints  # noqa: E402
from src.ui.widgets.session_panel import SessionPanel  # noqa: E402
from src.ui.command_provider import SlashCommandProvider  # noqa: E402
from src.core import config as citrine_config  # noqa: E402

logger = logging.getLogger("citrine.tui")

HISTORY_FILE = Path.home() / ".citrine_prompt_history"
MAX_RECENT_TOOLS = int(citrine_config.get("ui.max_recent_tools", 8))

CITRINE_INSTALL_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = Path.cwd().resolve()

# ─── The App ─────────────────────────────────────────────────────────────────


class CitrineOS(UIBridgeMixin, MessageHandlersMixin, App):
    CSS_PATH = "citrine.tcss"

    # Adds /commands to Textual's built-in ctrl+p palette (System commands stay too).
    COMMANDS = App.COMMANDS | {SlashCommandProvider}

    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit"),
        Binding("ctrl+l", "clear_chat", "Clear"),
        Binding("ctrl+h", "home", "Home", show=True),
        # show=True: aborting a runaway/expensive turn is a safety-critical
        # action and must not be hidden from the footer.
        Binding("escape", "abort", "Abort", show=True),
        Binding("ctrl+b", "toggle_sidebar", "Sidebar"),
        Binding("ctrl+y", "copy_last", "Copy Last", priority=True, show=True),
        Binding("ctrl+r", "read_last", "Read Last", priority=True, show=True),
        Binding("pageup", "scroll_up", "PgUp", show=True),
        Binding("pagedown", "scroll_down", "PgDn", show=True),
        Binding("end", "jump_to_bottom", "End", show=True),
    ]

    def __init__(self):
        super().__init__()
        self.ui_bridge = self
        self._install_dir = CITRINE_INSTALL_DIR

        # Composition Controllers
        self.sessions = SessionController(self)
        self.memory_status = MemoryStatusController(self)
        self.murmurs = MurmurController(self, CITRINE_INSTALL_DIR)
        self.stt = STTController(self)

        from src.core.commands import COMMAND_REGISTRY

        self.slash_commands = {}
        for cmd in COMMAND_REGISTRY:
            handler = getattr(self, cmd.handler_method, None)
            self.slash_commands[f"/{cmd.name}"] = (cmd.description, handler)
            for alias in cmd.aliases:
                self.slash_commands[f"/{alias}"] = (f"Alias for /{cmd.name}", handler)

        # Base dependencies (do NOT initialize Agent or Scribe yet)
        self.kernel = KernelAdapter()
        self.prompt_builder = PromptBuilder()
        from src.tools.tool_executor import registry, ToolExecutor

        self.tool_executor = ToolExecutor(
            WORKSPACE_ROOT, CITRINE_INSTALL_DIR
        )
        self.tool_registry: Any = registry
        self.tool_registry.discover_builtin_tools()

        # State variables to be lazy-loaded
        self.session_id: str | None = None
        self.scribe: MemoryScribe | None = None
        self.agent: ReActAgent | None = None
        self.turns_folder: str | None = None

        self.session_log = SessionLog()
        self.turn_count = 1
        self._recent_tools: deque = deque(maxlen=MAX_RECENT_TOOLS)
        self._active_terminals: dict[str, Any] = {}
        self._active_worker = None
        self._active_stream = None
        self._timeline: VerticalScroll | None = None
        self._panel: AgentStatePanel | None = None
        self._status_bar: StatusBar | None = None
        self._history_input: HistoryInput | None = None
        self._slash_hints: Any | None = None
        self._user_scrolled_up = False
        self._banner_widget: Any = None
        self._active_work_group: Any = None
        self._pending_next_steps: list[str] = []
        self._active_mode: str = "agent"
        self._agent_busy: bool = False
        self._last_scroll_time: float = 0.0
        self._stt_pulse_timer = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            yield SessionPanel(workspace_root=WORKSPACE_ROOT)
            with Vertical(id="main-pane"):
                yield VerticalScroll(id="chat-timeline")
                yield SlashHints(id="slash-hints", classes="slash-hints")
                yield StatusBar()
                with Horizontal(id="prompt-bar", classes="prompt-bar"):
                    yield Label("❯", id="prompt-label")
                    yield HistoryInput(history_file=HISTORY_FILE, placeholder="Ask anything… (Shift+Enter for multiline)")
                    yield Label("Working...", id="prompt-working-indicator")
                    yield Button("🎙️", id="stt-toggle")
            yield AgentStatePanel()
        yield Footer()

    async def on_mount(self) -> None:
        from src.core.boot import sanitize_loggers
        sanitize_loggers()
        self._prewarm_markdown()

        from src.core.workspace import WorkspaceManager

        self.workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

        self.workspace_mgr.ensure_critical_system_files()
        self.workspace_mgr.generate_local_index()
        self.workspace_mgr.update_master_index()

        self._last_activity_time = time.time()
        murmur_interval = float(citrine_config.get("murmurs.check_interval", 60))
        self.set_interval(murmur_interval, self.murmurs.check_ambient)
        self._timeline = self.query_one("#chat-timeline", VerticalScroll)
        self._panel = self.query_one(AgentStatePanel)
        self._panel.display = False  # Hidden until first prompt
        self._session_panel = self.query_one(SessionPanel)
        self._status_bar = self.query_one(StatusBar)
        self._history_input = self.query_one(HistoryInput)
        self._slash_hints = self.query_one("#slash-hints", SlashHints)
        self._slash_hints.display = False

        # Start memory status polling (MemoryStatusController)
        self.memory_status.start_polling(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

        # Eager Session Initialization
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        self.turns_folder = str(self.scribe.turns_dir)

        # Attach active session context to the tool executor
        self.tool_executor.bind_session(self.session_id, self.scribe)

        # Initialize the agent with the session-specific folders
        self.agent = ReActAgent(
            self.kernel,
            self.ui_bridge,
            self.scribe,
            tool_registry=self.tool_registry,
        )

        await self.tool_registry.initialize(workspace_root=WORKSPACE_ROOT)

        self._mount_welcome_banner()
        # Delayed focus to ensure CSS :focus-within triggers after mount
        self.set_timer(0.1, self._focus_prompt)

    async def on_unmount(self) -> None:
        # 1. Kill the STT and TTS engines first
        try:
            from src.audio.stt_engine import get_stt

            get_stt().shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown STT: {e}")

        try:
            tts.shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown TTS: {e}")

        # Shutdown Tool Registry
        try:
            await self.tool_registry.shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown tool registry: {e}")

    @work(thread=True)
    def _prewarm_markdown(self) -> None:
        """Forces tree-sitter / Pygments grammars to load into memory to prevent first-turn streaming lag."""
        try:
            # Warm up markdown_it
            from markdown_it import MarkdownIt

            md = MarkdownIt("gfm-like")
            md.parse("```python\nprint('warmup')\n```")

            # Warm up Pygments (the real culprit of the freeze)
            from pygments.lexers import get_lexer_by_name

            for lang in [
                "python",
                "bash",
                "json",
                "markdown",
                "text",
                "javascript",
                "typescript",
                "yaml",
                "html",
                "css",
            ]:
                try:
                    get_lexer_by_name(lang)
                except Exception:
                    pass
        except Exception as e:
            logger.debug(f"Failed to prewarm markdown: {e}")

    def _focus_prompt(self) -> None:
        """Explicitly focus the prompt bar with a visual indicator."""
        if self._history_input:
            self._history_input.focus()

    def _mount_welcome_banner(self) -> None:
        try:
            width = self.size.width
        except Exception:
            width = 120

        self._banner_widget = create_banner_widget(width)
        if self._timeline:
            self._timeline.mount(self._banner_widget)

    def _dismiss_banner(self) -> None:
        """Remove the welcome banner. Called on first user submission."""
        banner = getattr(self, "_banner_widget", None)
        if banner is not None:
            try:
                banner.remove()
            except Exception as e:
                logger.debug(f"Failed to remove banner: {e}", exc_info=True)
            self._banner_widget = None



    def on_resize(self, event) -> None:
        if event.size.width < 110:
            self.add_class("-narrow")
        else:
            self.remove_class("-narrow")

    # ── Sidebar / scroll / copy actions ─────────────────────────────────────

    def action_toggle_sidebar(self) -> None:
        if hasattr(self, "_session_panel") and self._session_panel:
            self._session_panel.display = not self._session_panel.display

    async def action_quit(self) -> None:
        """Every quit path (Ctrl+C, /exit, palette) shares one graceful route:
        abort any in-flight turn first, then run deterministic consolidation.
        """
        if self._agent_busy and self._active_worker and not self._active_worker.is_cancelled:
            self.action_abort()
        self._cmd_exit("")

    def action_copy_last(self) -> None:
        try:
            if not self.session_log.events:
                return
            for event in reversed(self.session_log.events):
                if event.kind == "assistant":
                    content = event.content or ""
                    self.copy_to_clipboard(content)
                    self.info("Copied last agent response to clipboard!")
                    break
        except Exception as e:
            self.error(f"Failed to copy: {e}")

    def action_read_last(self) -> None:
        try:
            if not self.session_log.events:
                return
            for event in reversed(self.session_log.events):
                if event.kind == "assistant":
                    content = event.content or ""
                    tts.speak(content)
                    self.info("Reading last agent response...")
                    break
        except Exception as e:
            self.error(f"Failed to read: {e}")

    def on_scroll(self, event) -> None:
        if self._timeline:
            self._user_scrolled_up = not self._timeline.is_vertical_scroll_end

    def action_scroll_up(self) -> None:
        if self._timeline:
            self._timeline.scroll_up()

    def action_scroll_down(self) -> None:
        if self._timeline:
            self._timeline.scroll_down()

    def action_jump_to_bottom(self) -> None:
        if self._timeline:
            self._timeline.scroll_end(animate=False)
            self._user_scrolled_up = False

    # ── User-facing actions ─────────────────────────────────────────────────

    def action_abort(self) -> None:
        if self._active_worker and not self._active_worker.is_cancelled:
            self._active_worker.cancel()
            self._active_worker = None
            self._active_stream = None
            # Immediately stop any in-progress TTS playback and clear pending speech
            tts.interrupt()
            self.warn("Action aborted by user.")
            self.notify("Aborted", severity="warning", timeout=2)
            self.update_status("Idle", None, None)
            self._reenable_input()

    def action_clear_chat(self, notify: bool = True) -> None:
        self.session_log = SessionLog()
        self.turn_count = 1
        self._recent_tools.clear()
        if self._timeline:
            for child in list(self._timeline.children):
                child.remove()
        self._active_stream = None
        self._active_work_group = None
        self._active_mode = "agent"

        if hasattr(self, "scribe") and self.scribe:
            try:
                wm_file = self.scribe.session_dir / "working_memory.md"
                if wm_file.exists():
                    wm_file.write_text("", encoding="utf-8")
            except Exception:
                pass

        if self._panel:
            self._panel.turn_count = 1
            self._panel.skill = "—"
            self._panel.recent_tools = ()
            self._panel.tools_used = 0
            self._panel.turn_tool_count = 0
            self._panel.turn_tool_errors = 0

        if notify:
            self.notify("Cognitive timeline cleared", severity="information", timeout=2)
            self.info("Cognitive timeline cleared.")

    @work(exclusive=True)
    async def action_home(self) -> None:
        self.update_status("Returning to Home...", None, None)

        # 1. Clear chat
        self.action_clear_chat(notify=False)

        # 2. Reset session
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()
        self.turns_folder = str(self.scribe.turns_dir)

        self.tool_executor.bind_session(self.session_id, self.scribe)
        if self.agent:
            self.agent.scribe = self.scribe

        # 3. Mount welcome banner
        self._mount_welcome_banner()

        # 4. Refresh sidebar
        if hasattr(self, "_session_panel") and self._session_panel:
            self._session_panel.load_sessions()

        self.update_status("Idle", None, None)
        self.info("Returned to Home.")

    # ── Slash commands ──────────────────────────────────────────────────────

    def _handle_slash_command(self, raw: str) -> bool:
        """Returns True if `raw` was handled as a slash command (don't forward to agent)."""
        if not raw.startswith("/"):
            return False
        parts = raw.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        meta = self.slash_commands.get(cmd)
        if not meta:
            self.warn(f"Unknown command: {cmd}. Type /help to see available commands.")
            return True
        _desc, handler = meta
        if handler:
            try:
                handler(arg)
            except Exception as e:
                self.error(f"Command failed: {e}")
        return True

    def _cmd_help(self, _arg: str) -> None:
        from src.core.commands import COMMAND_REGISTRY

        table = Table(
            box=box.SIMPLE_HEAD,
            border_style=theme.BORDER_SUBTLE,
            header_style=f"bold {theme.PRIMARY}",
            expand=False,
            padding=(0, 2, 0, 0),
        )
        table.add_column("Command", style=f"bold {theme.ACCENT}")
        table.add_column("Aliases", style=theme.TEXT_DIM)
        table.add_column("Description", style=theme.TEXT)
        for cmd in COMMAND_REGISTRY:
            aliases = ", ".join(f"/{a}" for a in cmd.aliases) if cmd.aliases else "\u2014"
            table.add_row(f"/{cmd.name}", aliases, cmd.description)
        self.print_static_message(table)

    def _cmd_clear(self, _arg: str) -> None:
        self.action_clear_chat()

    def _cmd_home(self, _arg: str) -> None:
        self.action_home()

    def _cmd_copy(self, _arg: str) -> None:
        self.action_copy_last()

    def _cmd_sidebar(self, _arg: str) -> None:
        self.action_toggle_sidebar()

    def _cmd_skill(self, arg: str) -> None:
        skill = arg.strip()
        if not skill:
            self.warn("Usage: /skill <name>  (e.g. /skill agent)")
            return
        skill_clean = skill[:-3] if skill.endswith(".md") else skill
        skill_name = f"{skill_clean}.md"
        if self._panel:
            self._panel.skill = skill_name

        from src.core import workspace_manifest
        from src.tools.tool_executor import registry as tool_registry

        manifest_skills = workspace_manifest.load(WORKSPACE_ROOT).skills
        entry = next((s for s in manifest_skills if str(s.get("name", "")).lower() == skill_clean.lower()), None)
        if entry and entry.get("path"):
            skill_file = WORKSPACE_ROOT / ".citrine" / "skills" / entry["path"]
            if not skill_file.exists():
                skill_file = CITRINE_INSTALL_DIR / "skills" / entry["path"]
            if skill_file.exists():
                content = skill_file.read_text(encoding="utf-8")
                tools_list = workspace_manifest.parse_skill_allowed_tools(content)
                if tools_list:
                    for t_name in tools_list:
                        tool_registry.unlock_tool(t_name)
                    self.info(f"Active skill switched to {skill_name} ({len(tools_list)} tools unlocked)")
                    return

        self.info(f"Active skill set to {skill_name}")

    def _cmd_agent(self, _arg: str) -> None:
        self._active_mode = "agent"
        self.info("Mode: Agent — full agentic execution with tools.")

    def _cmd_plan(self, _arg: str) -> None:
        self._active_mode = "plan"
        self.info("Mode: Planning — produce a structured plan before acting.")

    def _cmd_chat(self, _arg: str) -> None:
        self._active_mode = "chat"
        self.info("Mode: Conversational — direct response, no tools.")

    def _cmd_consolidate(self, _arg: str) -> None:
        """Rebuild the MEMORY.md index on demand from memory staging folders."""
        try:
            if self.scribe is not None:
                self.scribe.rebuild_index()
                self.info("Memory index (MEMORY.md) consolidated.")
            else:
                self.warn("Memory scribe unavailable.")
        except Exception as e:
            logger.error("Failed to consolidate memory index: %s", e)
            self.error(f"Consolidation failed: {e}")

    def _cmd_undo(self, arg: str) -> None:
        """Rollback the most recent turn and restore workspace."""
        if not self.session_id:
            self.warn("No active session to undo.")
            return

        from src.core.checkpoint import checkpoint_mgr

        target = self.turn_count
        if self.session_log.events:
            target = max((e.turn for e in self.session_log.events), default=1)
        if arg.strip().isdigit():
            target = int(arg.strip())

        reverted = checkpoint_mgr.rollback_to_checkpoint(WORKSPACE_ROOT, self.session_id, target)
        self.session_log.events = [
            e for e in self.session_log.events if getattr(e, "turn", 1) < target
        ]
        self.turn_count = max(1, target - 1)
        if self._panel:
            self._panel.turn_count = self.turn_count

        if self.scribe and self.scribe.turns_dir.exists():
            import shutil
            import orjson
            for t_dir in sorted(self.scribe.turns_dir.glob("turn_*")):
                ch_file = t_dir / "chat_history.json"
                if ch_file.exists():
                    try:
                        s_log = SessionLog.from_disk(ch_file)
                        max_t = max((e.turn for e in s_log.events), default=0)
                        if max_t >= target:
                            shutil.rmtree(t_dir, ignore_errors=True)
                    except Exception as e:
                        logger.warning("Error inspecting turn dir %s during undo: %s", t_dir, e)

            remaining_turns = sorted(self.scribe.turns_dir.glob("turn_*"))
            if remaining_turns:
                latest_dir = remaining_turns[-1]
                ch_file = latest_dir / "chat_history.json"
                try:
                    ch_file.write_bytes(
                        orjson.dumps(self.session_log.to_disk(), option=orjson.OPT_INDENT_2)
                    )
                except Exception as e:
                    logger.warning("Failed to update chat_history.json in %s: %s", latest_dir, e)

        self.info(f"Rolled back turn {target} ({len(reverted)} files reverted).")

    def _cmd_exit(self, _arg: str) -> None:
        self._consolidate_and_exit()

    def _consolidate_and_exit(self) -> None:
        """Deterministic exit hook: rebuild the MEMORY.md index and exit.

        No LLM call — FTS tables are already maintained per-turn by the
        scribe, so shutdown is instant and cannot fail on the network.
        """
        try:
            if self.scribe is not None and self.session_log.events:
                self.scribe.consolidate()
        except Exception as e:
            logger.error("Failed to consolidate session: %s", e)
        finally:
            self.exit()

    # ── Slash hint dropdown ─────────────────────────────────────────────────

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        """Show/hide the slash-hint dropdown as the user types."""
        self._last_activity_time = time.time()
        if not isinstance(event.text_area, HistoryInput) or not self._slash_hints:
            return

        value = event.text_area.text
        if not value.startswith("/"):
            self._slash_hints.hide()
            return

        prefix = value.lower().split(maxsplit=1)[0]
        matches = [
            (cmd, desc)
            for cmd, (desc, _) in self.slash_commands.items()
            if cmd.startswith(prefix)
        ]
        self._slash_hints.update_matches(matches)

    def on_key(self, event) -> None:
        if event.key not in (
            "shift",
            "ctrl",
            "alt",
            "meta",
            "shift_l",
            "shift_r",
            "ctrl_l",
            "ctrl_r",
            "alt_l",
            "alt_r",
            "meta_l",
            "meta_r",
            "super",
        ):
            self._last_activity_time = time.time()

    def on_mouse_down(self, event) -> None:
        self._last_activity_time = time.time()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.has_class("next-step-button"):
            label = str(event.button.label)
            if label.startswith("→ "):
                label = label[2:]

            if self._history_input:
                self._history_input.value = label
                self.post_message(HistoryInput.Submitted(self._history_input, label))

            if hasattr(self, "_pending_next_steps") and label in self._pending_next_steps:
                self._pending_next_steps.remove(label)

            for container in self.query(".next-steps-container"):
                container.remove()

            return

        if event.button.id == "stt-toggle":
            self.stt.toggle(event.button)
            return

    def on_mouse_scroll_down(self, event) -> None:
        self._last_activity_time = time.time()

    def on_mouse_scroll_up(self, event) -> None:
        self._last_activity_time = time.time()

    # ── Input handler ───────────────────────────────────────────────────────

    async def on_history_input_submitted(self, message: HistoryInput.Submitted) -> None:
        user_input = message.value.strip()
        if not user_input:
            return

        if isinstance(message.input, HistoryInput):
            message.input.append_history(user_input)
        message.input.value = ""

        self._user_scrolled_up = False

        # Hide slash hints if visible
        if self._slash_hints:
            self._slash_hints.hide()

        # Show agent panel on first prompt
        if self._panel and not self._panel.display:
            self._panel.display = True

        # Eagerly set title cache and refresh sidebar — only for real prompts, not slash commands.
        if not user_input.startswith("/") and hasattr(self, "_session_panel") and self._session_panel and self.session_id:
            # Ensure the session folder exists on disk before the sidebar scans for it.
            # (Session dirs are lazily created, so the first prompt must materialise it.)
            if self.scribe:
                self.scribe.session_dir.mkdir(parents=True, exist_ok=True)
            title = user_input[:36] + ("…" if len(user_input) > 36 else "")
            self._session_panel._title_cache[self.session_id] = title
            self._session_panel.load_sessions()

        # Dismiss welcome banner on first input
        self._dismiss_banner()

        # Slash command? Route through the registry instead of the agent.
        if self._handle_slash_command(user_input):
            return

        # Increment the turn counter for subsequent prompts (turn 1 is the initial value).
        # This ensures the counter reflects the user's prompt count, not the agent's response count.
        if self.session_log.events:
            self._increment_turn()

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Mount turn header BEFORE the user message so the rule sits above it.
        # We mount via the bridge to keep a single mount point.
        self.print_turn_header(self.turn_count, timestamp)

        self.ui_bridge.print_user_message(user_input)

        self.session_log.append("user", user_input, timestamp, self.turn_count)

        if self._history_input:
            self._history_input.placeholder = ""
            self._history_input.disabled = True
        # Show working indicator in prompt bar
        try:
            prompt_bar = self.query_one("#prompt-bar")
            prompt_bar.add_class("-working")
        except Exception:
            pass
        self._active_worker = self.run_orchestrator_turn()

    @work(exclusive=True, thread=True)
    async def run_orchestrator_turn(self) -> None:
        """Delegates execution entirely to the agent's core engine, keeping the TUI thin."""
        assert self.agent is not None
        self._agent_busy = True
        self.update_status("Working", None, None)
        try:
            if self.session_id:
                from src.core.checkpoint import checkpoint_mgr
                checkpoint_mgr.create_checkpoint(WORKSPACE_ROOT, self.session_id, self.turn_count)

            await self.agent.execute_turn(
                session_log=self.session_log,
                prompt_builder=self.prompt_builder,
                turn_count=self.turn_count,
                workspace_root=WORKSPACE_ROOT,
                install_dir=CITRINE_INSTALL_DIR,
                active_mode=self._active_mode,
            )
        except Exception as e:
            import traceback

            tb = traceback.format_exc()
            logger.error("Orchestrator turn failed: %s", e, exc_info=True)
            self.error(f"System Error: {e}\n{tb}")
        finally:
            self._agent_busy = False
            # A finished turn counts as activity so the idle clock used by
            # ambient murmurs doesn't fire immediately after a long turn.
            self._last_activity_time = time.time()
            self._safe_finalize_stream()
            self.update_status("Idle")
            self._reenable_input()

    def _safe_finalize_stream(self) -> None:
        try:
            if getattr(self, "_active_stream", None) is not None:
                self.stream_finalize()
        except RuntimeError as e:
            logger.debug(f"Stream finalize aborted: {e}", exc_info=True)

    def _increment_turn(self) -> None:
        self.turn_count += 1
        self._sync_turn_count()

    def _sync_turn_count(self) -> None:
        if self._panel:
            self._panel.turn_count = self.turn_count
        if self._status_bar:
            self._status_bar.turn_display = self.turn_count

    def _reenable_input(self) -> None:
        from src.ui.messages import ReenableInput
        self.post_message(ReenableInput())

    # ── Session Management ──────────────────────────────────────────────────

    async def on_session_panel_session_selected(
        self, message: SessionPanel.SessionSelected
    ) -> None:
        await self.sessions.load_session(message.session_id)

    async def load_session(self, session_id: str) -> None:
        """Backward-compatible helper delegating to SessionController."""
        await self.sessions.load_session(session_id)


def main() -> None:
    CitrineOS().run()

    # Forcefully terminate to ensure all background threads (e.g. anyio, sounddevice, KokoroTTS)
    # die immediately instead of hanging the process in the background.

    os._exit(0)


if __name__ == "__main__":
    main()
