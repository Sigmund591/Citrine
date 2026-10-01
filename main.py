# Citrine v0.5.0
# main.py
# Purpose: Textual TUI entry point — thin orchestration layer.
#
# Lifecycle: on_mount/on_unmount delegate to BootstrapController.
# Slash commands: handled by CommandController.
# UI rendering & gestures: this file and src/tui/mixins/.

from __future__ import annotations

import logging
import os
import sys
import time
import traceback
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.core.boot import setup_environment

setup_environment()

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Footer, Label, TextArea

from src.agents.session_log import SessionLog

if TYPE_CHECKING:
    from src.agents.agent_loop import ReActAgent
    from src.agents.llm_adapter import LLMAdapter
    from src.core.workspace import WorkspaceManager
    from src.memory.memory_scribe import MemoryScribe
    from src.tools.registry import ToolRegistry
from src.audio.tts_engine import tts
from src.core import config as citrine_config
from src.tui.bridge import UIBridgeMixin
from src.tui.command_provider import SlashCommandProvider
from src.tui.controllers import (
    BootstrapController,
    CommandController,
    MemoryStatusController,
    MurmurController,
    SessionController,
    STTController,
)
from src.tui.mixins.message_handlers_mixin import MessageHandlersMixin
from src.tui.widgets.agent_panel import AgentStatePanel
from src.tui.widgets.banner import create_banner_widget
from src.tui.widgets.history_input import HistoryInput
from src.tui.widgets.session_panel import SessionPanel
from src.tui.widgets.slash_hints import SlashHints
from src.tui.widgets.status_bar import StatusBar

logger = logging.getLogger("citrine.tui")

HISTORY_FILE = Path.home() / ".citrine_prompt_history"
MAX_RECENT_TOOLS = int(citrine_config.get("ui.max_recent_tools", 8))

from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT

CITRINE_INSTALL_DIR = INSTALL_DIR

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
        self.commands = CommandController(self)

        # State variables to be lazy-loaded
        self.session_id: str | None = None
        self.scribe: MemoryScribe | None = None
        self.agent: ReActAgent | None = None
        self.workspace_mgr: WorkspaceManager | None = None
        self.llm: LLMAdapter | None = None
        self.tool_registry: ToolRegistry | None = None
        self.tool_executor: Any = None
        self.prompt_builder: Any = None
        self._last_activity_time: float = 0.0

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
        self._bootstrap: BootstrapController | None = None
        self._active_mode: str = "agent"
        self._agent_busy: bool = False
        self._last_scroll_time: float = 0.0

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

        # Widget query cache (compose() widgets are lifelong — safe to cache here)
        self._timeline = self.query_one("#chat-timeline", VerticalScroll)
        self._panel = self.query_one(AgentStatePanel)
        self._panel.display = False  # Hidden until first prompt
        self._session_panel = self.query_one(SessionPanel)
        self._status_bar = self.query_one(StatusBar)
        self._history_input = self.query_one(HistoryInput)
        self._slash_hints = self.query_one("#slash-hints", SlashHints)
        self._slash_hints.display = False

        # Bootstrap handles workspace init, llm, scribe, agent, banner
        self._bootstrap = BootstrapController(self)
        await self._bootstrap.bootstrap()

        # Update status bar model if llm resolved a model
        if self._status_bar and self.llm:
            model_name = self.llm.config.get("citrine_model")
            if model_name:
                self._status_bar.update_model(model_name)

        # Ambient controllers
        murmur_interval = float(citrine_config.get("murmurs.check_interval", 60))
        self.set_interval(murmur_interval, self.murmurs.check_ambient)
        self.memory_status.start_polling(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)

    async def on_unmount(self) -> None:
        if hasattr(self, "_bootstrap") and self._bootstrap is not None:
            await self._bootstrap.teardown()

    def _focus_prompt(self) -> None:
        """Explicitly focus the prompt bar with a visual indicator."""
        if self._history_input:
            self._history_input.focus()

    def _mount_welcome_banner(self) -> None:
        import shutil

        try:
            width = self.size.width or (self.console.size.width if hasattr(self, "console") else 0)
        except Exception:
            width = 0

        if not width or width <= 0:
            try:
                width = shutil.get_terminal_size().columns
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
        self.exit()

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
            if hasattr(self.scribe, "clear_working_memory") and callable(self.scribe.clear_working_memory):
                self.scribe.clear_working_memory()
            try:
                s_dir = getattr(self.scribe, "session_dir", None)
                if s_dir:
                    wm_f = Path(s_dir) / "working_memory.md"
                    if wm_f.exists():
                        wm_f.write_text("", encoding="utf-8")
            except OSError:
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
        await self.sessions.create_new_session()

        # 3. Mount welcome banner
        self._mount_welcome_banner()

        # 4. Refresh sidebar
        if hasattr(self, "_session_panel") and self._session_panel:
            self._session_panel.load_sessions()

        self.update_status("Idle", None, None)
        self.info("Returned to Home.")

    def _touch_activity(self) -> None:
        self._last_activity_time = time.time()

    # ── Slash hint dropdown ─────────────────────────────────────────────────

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        """Show/hide the slash-hint dropdown as the user types."""
        self._touch_activity()
        if not isinstance(event.text_area, HistoryInput) or not self._slash_hints:
            return

        value = event.text_area.text
        if not value.startswith("/"):
            self._slash_hints.hide()
            return

        prefix = value.lower().split(maxsplit=1)[0]
        matches = self.commands.get_matches(prefix)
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
            self._touch_activity()

    def on_mouse_down(self, event) -> None:
        self._touch_activity()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.has_class("next-step-button"):
            label = str(event.button.label)
            label = label.removeprefix("→ ")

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
        self._touch_activity()

    def on_mouse_scroll_up(self, event) -> None:
        self._touch_activity()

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

        # Slash command? Route through CommandController instead of the agent.
        if self.commands.dispatch(user_input):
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
            tb = traceback.format_exc()
            logger.exception("Orchestrator turn failed: %s", e)
            self.error(f"System Error: {e}\n{tb}")
        finally:
            self._agent_busy = False
            # A finished turn counts as activity so the idle clock used by
            # ambient murmurs doesn't fire immediately after a long turn.
            self._touch_activity()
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
        from src.tui.messages import ReenableInput
        self.post_message(ReenableInput())

    # ── Session Management ──────────────────────────────────────────────────

    async def on_session_panel_session_selected(
        self, message: SessionPanel.SessionSelected
    ) -> None:
        await self.sessions.load_session(message.session_id)


def main() -> None:
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower().strip()
        if cmd in ("web", "serve", "server"):
            from src.core.probes import is_web_available
            from src.web import WEB_DISABLED_NOTICE

            if not is_web_available():
                print(WEB_DISABLED_NOTICE, file=sys.stderr)
                sys.exit(1)
            from src.web.server import main as run_web

            run_web()
            return
        if cmd in ("--help", "-h", "help"):
            print("Citrine: Unified Agentic System for local LLMs\n")
            print("Usage:")
            print("  citrine            Launch interactive TUI (default)")
            print("  citrine web        Launch web server (FastAPI + React)")
            print("  citrine --help     Show this help message")
            return

    CitrineOS().run()

    # Forcefully terminate to ensure all background threads (e.g. anyio, sounddevice, KokoroTTS)
    # die immediately instead of hanging the process in the background.

    os._exit(0)


if __name__ == "__main__":
    main()
