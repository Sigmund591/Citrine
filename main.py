# Citrine v0.1.5
# main.py
# Version: 1
# Purpose: Textual TUI entry point — thin orchestration layer.

import warnings
from pathlib import Path
from typing import Any
from datetime import datetime
from collections import deque
import threading
import logging
import os

from dotenv import load_dotenv

load_dotenv()

# Mute ALSA C-level errors in the main process so they don't tear the TUI
try:
    import ctypes

    ERROR_HANDLER_FUNC = ctypes.CFUNCTYPE(
        None,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
    )

    def py_error_handler(filename, line, function, err, fmt):
        pass

    c_error_handler = ERROR_HANDLER_FUNC(py_error_handler)
    asound = ctypes.cdll.LoadLibrary("libasound.so.2")
    asound.snd_lib_error_set_handler(c_error_handler)
except Exception:
    pass

# Suppress noisy warnings from third-party libraries (pydantic, litellm, etc.)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", module=".*litellm.*")
warnings.filterwarnings("ignore", module=".*pydantic.*")

import sys
import litellm

litellm.suppress_debug_info = True

log_dir = Path.cwd().resolve() / ".citrine" / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.FileHandler(log_dir / "tui.log")],
    force=True,
)


def _sanitize_loggers():
    """Strips all stdout/stderr StreamHandlers from third-party libraries (LiteLLM, FastMCP, etc.)"""
    for name, l in logging.root.manager.loggerDict.items():
        if isinstance(l, logging.Logger):
            l.handlers = [
                h
                for h in l.handlers
                if getattr(h, "stream", None)
                not in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__)
            ]
            if "litellm" in name.lower():
                l.setLevel(logging.WARNING)
                l.propagate = False


_sanitize_loggers()

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll, Vertical
from textual.widgets import Footer, TextArea, Button, Label
from textual import work

import time
import random
import re
from rich.text import Text
from src.ui import theme

from src.daemon import IdleDaemon
from src.core.tts_engine import tts
from src.kernel.kernel_adapter import KernelAdapter
from src.memory.memory_scribe import MemoryScribe
from src.kernel.prompt_builder import PromptBuilder
from src.agents.agent_loop import ReActAgent
from src.ui.widgets.agent_panel import AgentStatePanel
from src.ui.widgets.history_input import HistoryInput
from src.ui.widgets.status_bar import StatusBar
from src.ui.widgets.banner import create_banner_widget
from src.ui.bridge import UIBridgeMixin
from src.ui.widgets.slash_hints import SlashHints
from src.ui.widgets.messages import ThinkingMessage
from src.ui.widgets.session_panel import SessionPanel
from src.core import config as citrine_config

logger = logging.getLogger("citrine.tui")

HISTORY_FILE = Path.home() / ".citrine_prompt_history"
MAX_RECENT_TOOLS = int(citrine_config.get("ui.max_recent_tools", 8))

CITRINE_INSTALL_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = Path.cwd().resolve()

# ─── The App ─────────────────────────────────────────────────────────────────


class CitrineOS(UIBridgeMixin, App):
    CSS_PATH = "citrine.tcss"

    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit"),
        Binding("ctrl+l", "clear_chat", "Clear"),
        Binding("ctrl+h", "home", "Home", show=True),
        Binding("escape", "abort", "Abort"),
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
        _sanitize_loggers()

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
            WORKSPACE_ROOT, CITRINE_INSTALL_DIR, kernel=self.kernel
        )
        self.tool_registry: Any = registry
        self.tool_registry.discover_builtin_tools()

        # State variables to be lazy-loaded
        self.session_id: str | None = None
        self.scribe: MemoryScribe | None = None
        self.agent: ReActAgent | None = None
        self.turns_folder: str | None = None

        self.chat_history: list[dict[str, Any]] = []
        self.turn_count = 1
        self._recent_tools: deque = deque(maxlen=MAX_RECENT_TOOLS)
        self._active_terminals: dict[str, Any] = {}
        self.daemon: IdleDaemon | None = None
        self._main_thread_id = threading.get_ident()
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
        self._pending_next_steps: set[str] = set()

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
                    yield Button("🎙️", id="stt-toggle")
            yield AgentStatePanel()
        yield Footer()

    async def on_mount(self) -> None:
        _sanitize_loggers()
        self._prewarm_markdown()

        from src.core.workspace import WorkspaceManager

        self.workspace_mgr = WorkspaceManager(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

        self.workspace_mgr.ensure_critical_system_files()
        self.workspace_mgr.generate_local_index()
        self.workspace_mgr.update_master_index()

        self._last_activity_time = time.time()
        murmur_interval = float(citrine_config.get("murmurs.check_interval", 60))
        self.set_interval(murmur_interval, self._check_ambient_murmur)
        self._timeline = self.query_one("#chat-timeline", VerticalScroll)
        self._panel = self.query_one(AgentStatePanel)
        self._panel.display = False  # Hidden until first prompt
        self._session_panel = self.query_one(SessionPanel)
        self._status_bar = self.query_one(StatusBar)
        self._history_input = self.query_one(HistoryInput)
        self._slash_hints = self.query_one("#slash-hints", SlashHints)
        self._slash_hints.display = False

        # Eager Session Initialization
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        await self.scribe.initialize()

        self.turns_folder = str(self.scribe.turns_dir)

        # Attach active session context to the tool executor
        self.tool_executor.session_id = self.session_id
        self.tool_executor.session_dir = self.scribe.session_dir

        # Initialize MCP Client Manager (started asynchronously in the background)
        from src.tools.mcp_client import MCPClientManager

        self.mcp_client_manager = MCPClientManager(
            WORKSPACE_ROOT, CITRINE_INSTALL_DIR, session_id=self.session_id
        )
        self.tool_registry = self.mcp_client_manager

        # Initialize the agent with the session-specific folders
        self.agent = ReActAgent(
            self.kernel,
            self.ui_bridge,
            self.scribe,
            tool_registry=self.tool_registry,
        )

        self._mount_welcome_banner()
        # Delayed focus to ensure CSS :focus-within triggers after mount
        self.set_timer(0.1, self._focus_prompt)

        # Start MCP connection in the background to prevent startup blocking
        self._start_mcp_client()

        # IdleDaemon
        daemon_interval = int(citrine_config.get("memory.daemon_check_interval", 10))
        self.daemon_task = IdleDaemon(
            workspace_root=WORKSPACE_ROOT,
            install_dir=CITRINE_INSTALL_DIR,
            check_interval=daemon_interval,
            status_callback=self.update_status,
        )
        self.daemon_task.start()

    async def on_unmount(self) -> None:
        # 1. Kill the STT and TTS engines first
        try:
            from src.core.stt_engine import get_stt

            get_stt().shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown STT: {e}")

        try:
            from src.core.tts_engine import tts

            tts.shutdown()
        except Exception as e:
            logger.error(f"Failed to cleanly shutdown TTS: {e}")

        # 2. Existing cleanups
        if hasattr(self, "mcp_client_manager") and self.mcp_client_manager:
            await self.mcp_client_manager.stop()
        if hasattr(self, "daemon_task") and self.daemon_task:
            await self.daemon_task.stop()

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

    @work(exclusive=True)
    async def _start_mcp_client(self) -> None:
        """Start the MCP Client connection loop in the background to prevent startup blocking."""
        self.update_status("Connecting to MCP...")
        try:
            await self.mcp_client_manager.start()
            self.update_status("Idle")
            # Refresh the banner widget to show newly loaded tools if the user hasn't dismissed it
            if getattr(self, "_banner_widget", None) is not None:
                await self._refresh_welcome_banner()
        except Exception as e:
            logger.error("Failed to connect to MCP: %s", e)
            self.error(f"Failed to connect to MCP server: {e}")
            self.update_status("MCP Connect Error")

    async def _refresh_welcome_banner(self) -> None:
        """Re-mount the welcome banner so compose() runs again and loads the categorized tools list."""
        banner = getattr(self, "_banner_widget", None)
        if banner is not None:
            try:
                await banner.remove()
            except Exception:
                pass
            self._mount_welcome_banner()

    def on_resize(self, event) -> None:
        if event.size.width < 110:
            self.add_class("-narrow")
        else:
            self.remove_class("-narrow")

    # ── Sidebar / scroll / copy actions ─────────────────────────────────────

    def action_toggle_sidebar(self) -> None:
        if hasattr(self, "_session_panel") and self._session_panel:
            self._session_panel.display = not self._session_panel.display

    def action_copy_last(self) -> None:
        try:
            if not self.chat_history:
                return
            for msg in reversed(self.chat_history):
                if msg.get("role") == "assistant":
                    content = msg.get("content", "")
                    self.copy_to_clipboard(content)
                    self.info("Copied last agent response to clipboard!")
                    break
        except Exception as e:
            self.error(f"Failed to copy: {e}")

    def action_read_last(self) -> None:
        try:
            if not self.chat_history:
                return
            for msg in reversed(self.chat_history):
                if msg.get("role") == "assistant":
                    content = msg.get("content", "")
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
        self.chat_history.clear()
        self.turn_count = 1
        self._recent_tools.clear()
        if self._timeline:
            for child in list(self._timeline.children):
                child.remove()
        self._active_stream = None
        self._active_work_group = None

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
        
        self.tool_executor.session_id = self.session_id
        self.tool_executor.session_dir = self.scribe.session_dir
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
        lines = [f"[bold {theme.PRIMARY}]Available commands:[/bold {theme.PRIMARY}]"]
        for cmd, (desc, _) in self.slash_commands.items():
            lines.append(
                f"  [{theme.ACCENT}]{cmd:<10}[/{theme.ACCENT}] [{theme.TEXT_DIM}]{desc}[/{theme.TEXT_DIM}]"
            )
        self.print_static_message(Text.from_markup("\n".join(lines)))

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
        # Match the '.md' convention used by set_turn
        skill_name = skill if skill.endswith(".md") else f"{skill}.md"
        if self._panel:
            self._panel.skill = skill_name
        self.info(f"Active skill switched to {skill_name}")

    def _cmd_exit(self, _arg: str) -> None:
        self.update_status("Summarizing session before exit...", None, None)
        self._summarize_and_exit()

    @work(exclusive=True)
    async def _summarize_and_exit(self) -> None:
        try:
            if not self.chat_history:
                return

            if self.scribe is not None:
                from src.core.schemas import KernelRequest

                history_text = self.scribe.get_session_chronology()
                if not history_text or history_text == "No turns recorded.":
                    if self.chat_history:
                        history_text = self.scribe._format_chat_history(
                            self.chat_history
                        )
                    else:
                        history_text = "No history available."

                # Safeguard: truncate characters if history is excessively large
                exit_max_chars = int(citrine_config.get("memory.exit_summary_max_chars", 60000))
                if len(history_text) > exit_max_chars:
                    history_text = (
                        "... (earlier turns omitted) ...\n" + history_text[-exit_max_chars:]
                    )

                prompt = "Summarize the key events, goals, and findings from this session into a concise scratchpad log. Output ONLY the markdown text for the scratchpad."

                request = KernelRequest(
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": history_text},
                    ],
                    model=self.agent.citrine_model
                    if self.agent
                    else self.kernel.config.get("citrine_model", "gpt-4o"),
                    max_output_tokens=2000,
                    context_window=16384,
                    temperature=0.3,
                )

                response = await self.kernel.generate(request)
                summary_text = (
                    response.text.strip() if response and response.text else ""
                )

                # Fallback: if generation returns empty or fails, write raw chronology to prevent 0-byte file
                if not summary_text:
                    summary_text = f"# Session Summary\n\n(Warning: Summary generation returned an empty response. Falling back to the raw chronology below.)\n\n{history_text}"

                scratchpad_file = self.scribe.session_dir / "session_summary.md"
                scratchpad_file.parent.mkdir(parents=True, exist_ok=True)
                scratchpad_file.write_text(summary_text, encoding="utf-8")
        except Exception as e:
            logger.error("Failed to summarize session: %s", e)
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
            from src.core.stt_engine import get_stt
            import logging

            log = logging.getLogger("citrine.stt_debug")
            stt = get_stt()
            log.info(f"Button pressed. Current is_listening: {stt._is_listening}")

            if stt._is_listening:
                log.info("Attempting to stop listening...")
                stt.stop_listening()
                if hasattr(self, "_stt_pulse_timer") and self._stt_pulse_timer:
                    self._stt_pulse_timer.stop()
                    self._stt_pulse_timer = None
                event.button.variant = "default"
                event.button.label = "🎙️"
                event.button.remove_class("stt-recording")
                event.button.remove_class("stt-recording-pulse")
                self.update_status("Idle")
                log.info("UI updated to Idle.")
            else:
                log.info("Attempting to start listening...")
                event.button.variant = "error"
                event.button.label = "🛑"
                event.button.add_class("stt-recording")
                
                def toggle_pulse():
                    try:
                        btn = self.query_one("#stt-toggle")
                        if btn.has_class("stt-recording-pulse"):
                            btn.remove_class("stt-recording-pulse")
                        else:
                            btn.add_class("stt-recording-pulse")
                    except Exception:
                        pass

                self._stt_pulse_timer = self.set_interval(0.75, toggle_pulse)
                self.update_status("Listening...")

                def on_transcription(text: str):
                    self.call_from_thread(self._handle_transcription, text)

                stt.start_listening(on_transcription)
                log.info("UI updated to Listening.")

    def _handle_transcription(self, text: str):
        log_dir = WORKSPACE_ROOT / ".citrine" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "stt_debug.txt", "a") as f:
            f.write(
                f"[_handle_transcription] Received text in UI thread: '{text}' | Has history input: {bool(self._history_input)}\n"
            )
        if self._history_input:
            current = self._history_input.value
            self._history_input.value = f"{current} {text}".strip()
            self._history_input.action_cursor_line_end()

    def on_mouse_scroll_down(self, event) -> None:
        self._last_activity_time = time.time()

    def on_mouse_scroll_up(self, event) -> None:
        self._last_activity_time = time.time()

    def _check_ambient_murmur(self) -> None:
        """Play a subtle murmur if the UI is idle for the configured threshold."""
        config_enabled = citrine_config.get("murmurs.enabled", False)
        env_enabled = os.environ.get("CITRINE_MURMUR_ENABLED", "false").lower() == "true"
        if not (config_enabled or env_enabled):
            return

        idle_threshold = int(citrine_config.get("murmurs.idle_threshold", 180))
        if self._status_bar is not None and self._status_bar.state == "Idle":
            if time.time() - getattr(self, "_last_activity_time", time.time()) > idle_threshold:
                if not hasattr(self, "_cached_murmurs"):
                    self._cached_murmurs = []
                    try:
                        import yaml

                        murmurs_file = CITRINE_INSTALL_DIR / ".citrine" / "murmurs.yaml"
                        if murmurs_file.exists():
                            with open(murmurs_file, "r", encoding="utf-8") as f:
                                data = yaml.safe_load(f)
                                if data and isinstance(data, dict) and "murmurs" in data:
                                    self._cached_murmurs = data["murmurs"]
                    except Exception as e:
                        logger.error(f"Failed to load murmurs.yaml: {e}")

                    if not self._cached_murmurs:
                        self._cached_murmurs = ["[dim]✦ Citrine is stagnant.[/dim]"]
                selected = random.choice(self._cached_murmurs)

                clean_text = re.sub(r"\[dim\]|\[/dim\]|✦|⚙|⚡|✿", "", selected).strip()
                if "\n" in clean_text:
                    first_line, rest = clean_text.split("\n", 1)
                    if first_line.strip().endswith(":"):
                        clean_text = rest.strip()
                if not clean_text.endswith("..."):
                    clean_text += "..."

                murmur_msg = ThinkingMessage(
                    content=clean_text, title="Citrine (Ambient)"
                )

                # We are in the main UI thread (via set_interval), so just mount it directly
                if self._timeline is not None:
                    self._timeline.mount(murmur_msg)
                murmur_msg.finalize_stream()
                self.ui_bridge._throttled_scroll(force=True)

                config_tts = citrine_config.get("murmurs.tts", False)
                env_tts = os.environ.get("CITRINE_MURMUR_TTS", "false").lower() == "true"
                if config_tts or env_tts:
                    tts.speak(clean_text)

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

        # Eagerly set title cache and refresh sidebar
        if hasattr(self, "_session_panel") and self._session_panel and self.session_id:
            title = user_input[:36] + ("…" if len(user_input) > 36 else "")
            self._session_panel._title_cache[self.session_id] = title
            self._session_panel.load_sessions()

        # Dismiss welcome banner on first input
        self._dismiss_banner()

        # Slash command? Route through the registry instead of the agent.
        if self._handle_slash_command(user_input):
            return

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Mount turn header BEFORE the user message so the rule sits above it.
        # We mount via the bridge to keep a single mount point.
        self.print_turn_header(self.turn_count, timestamp)

        self.ui_bridge.print_user_message(user_input)

        formatted_content = f"[TURN {self.turn_count:02d}] [{timestamp}]\n{user_input}"
        self.chat_history.append(
            {
                "role": "user",
                "content": formatted_content,
                "raw_content": user_input,
                "timestamp": timestamp,
                "turn": self.turn_count,
            }
        )

        if self._history_input:
            self._history_input.placeholder = "Working..."
            self._history_input.disabled = True
        self._active_worker = self.run_orchestrator_turn()

    @work(exclusive=True)
    async def run_orchestrator_turn(self) -> None:
        """Delegates execution entirely to the agent's core engine, keeping the TUI thin."""
        assert self.agent is not None
        self.update_status("Working", None, None)
        try:
            await self.agent.execute_turn(
                chat_history=self.chat_history,
                prompt_builder=self.prompt_builder,
                tool_executor=self.tool_executor,
                turn_count=self.turn_count,
                workspace_root=WORKSPACE_ROOT,
                install_dir=CITRINE_INSTALL_DIR,
            )
            self._increment_turn()
        except Exception as e:
            import traceback

            tb = traceback.format_exc()
            logger.error("Orchestrator turn failed: %s", e, exc_info=True)
            self.error(f"System Error: {e}\n{tb}")
        finally:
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

    def _reenable_input(self) -> None:
        if self._history_input:
            self._history_input.disabled = False
            self._history_input.placeholder = "Ask anything… (Shift+Enter for multiline)"
            self._history_input.focus()

    # ── Session Management ──────────────────────────────────────────────────

    async def on_session_panel_session_selected(
        self, message: SessionPanel.SessionSelected
    ) -> None:
        await self.load_session(message.session_id)

    async def load_session(self, session_id: str) -> None:
        self.update_status(f"Loading session {session_id}...", None, None)

        # 1. Clear current chat UI without notification spam
        self.action_clear_chat(notify=False)

        # 2. Update session variables
        self.session_id = session_id
        self.scribe = MemoryScribe(WORKSPACE_ROOT, session_id)
        await self.scribe.initialize()

        self.turns_folder = str(self.scribe.turns_dir)
        self.tool_executor.session_id = self.session_id
        self.tool_executor.session_dir = self.scribe.session_dir
        if self.agent:
            self.agent.scribe = self.scribe

        # 3. Load latest turn's chat_history.json
        import json

        history_loaded = False
        if self.scribe.turns_dir.exists():
            turns = sorted(list(self.scribe.turns_dir.glob("turn_*")))
            if turns:
                latest_turn = turns[-1]
                history_file = latest_turn / "chat_history.json"
                if history_file.exists():
                    try:
                        self.chat_history = json.loads(
                            history_file.read_text(encoding="utf-8")
                        )
                        history_loaded = True
                    except Exception as e:
                        logger.error(f"Failed to load chat_history.json: {e}")

        # 4. Re-mount UI visually
        if history_loaded and self.chat_history:
            if self._panel:
                self._panel.display = True

            # Simple mounting of basic messages
            from src.ui.widgets.messages import UserMessage, AgentMessage, TurnHeader, SystemMessage

            for msg in self.chat_history:
                role = msg.get("role")
                if role == "system":
                    continue

                content = str(msg.get("raw_content", msg.get("content", "")))
                timestamp = msg.get("timestamp", "")

                if role == "user":
                    turn_num = msg.get("turn", 1)
                    if self._timeline:
                        await self._timeline.mount(
                            TurnHeader(turn_number=turn_num, timestamp=timestamp)
                        )
                        await self._timeline.mount(
                            UserMessage(content, timestamp=timestamp)
                        )
                elif role == "assistant":
                    if not content.strip() and "tool_calls" in msg:
                        continue # Skip empty assistant messages that just make tool calls
                    
                    # Recreate an AgentMessage with finalized stream
                    if content.strip():
                        agent_msg = AgentMessage(content=content, title="Agent")
                        if self._timeline:
                            await self._timeline.mount(agent_msg)
                        agent_msg.finalize_stream()
                elif role == "tool":
                    tool_name = msg.get("name", "unknown")
                    is_error = content.startswith("<tool_response>\n[TOOL ERROR]") or content.startswith("[TOOL ERROR]")
                    icon = "✗" if is_error else "✓"
                    level = "error" if is_error else "info"
                    tool_msg = SystemMessage(
                        content=f"{icon} {tool_name} → {len(content):,} chars",
                        level=level,
                    )
                    if self._timeline:
                        await self._timeline.mount(tool_msg)

            self.turn_count = self.chat_history[-1].get("turn", 0) + 1
            if self._timeline:
                self._timeline.scroll_end(animate=False)
            self.update_status("Idle", None, None)
        else:
            self.update_status("Idle", None, None)
            self.info("Created new session context for older session.")


def main() -> None:
    CitrineOS().run()

    # Forcefully terminate to ensure all background threads (e.g. anyio, sounddevice, KokoroTTS, MCP)
    # die immediately instead of hanging the process in the background.
    import os

    os._exit(0)


if __name__ == "__main__":
    main()
