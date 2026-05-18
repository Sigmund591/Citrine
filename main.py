# Citrine v0.0.2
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

# Suppress noisy warnings from third-party libraries (pydantic, litellm, etc.)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", module=".*litellm.*")
warnings.filterwarnings("ignore", module=".*pydantic.*")

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll, Vertical
from textual.widgets import Input, Footer, Static, TextArea
from textual import work

import uuid
import os
import time
import random
import re
from rich.text import Text
from src.ui import theme

from src.daemon import IdleDaemon
from src.core.tts_engine import tts
from src.kernel.kernel_adapter import KernelAdapter
from src.core.telemetry import TelemetryEmitter
from src.memory.memory_scribe import MemoryScribe
from src.kernel.prompt_builder import PromptBuilder
from src.tools.tool_executor import ToolExecutor
from src.agents.agent_loop import ReActAgent
from src.ui.widgets.agent_panel import AgentStatePanel
from src.ui.widgets.history_input import HistoryInput
from src.ui.widgets.status_bar import StatusBar
from src.ui.widgets.banner import create_banner_widget
from src.ui.bridge import UIBridgeMixin

logger = logging.getLogger("citrine.tui")

HISTORY_FILE = Path.home() / ".citrine_prompt_history"
MAX_RECENT_TOOLS = 8


# ─── The App ─────────────────────────────────────────────────────────────────

class CitrineOS(UIBridgeMixin, App):
    CSS_PATH = "citrine.tcss"

    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit"),
        Binding("ctrl+l", "clear_chat", "Clear"),
        Binding("escape", "abort", "Abort"),
        Binding("ctrl+b", "toggle_sidebar", "Sidebar"),
        Binding("ctrl+y", "copy_last", "Copy Last"),
        Binding("pageup", "scroll_up", "PgUp", show=True),
        Binding("pagedown", "scroll_down", "PgDn", show=True),
        Binding("end", "jump_to_bottom", "End", show=True),
    ]

    def __init__(self):
        super().__init__()
        self.ui_bridge = self
        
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
        self.tool_executor = ToolExecutor(WORKSPACE_ROOT)
        self.tool_registry = registry
        self.tool_registry.discover_builtin_tools()
        
        # State variables to be lazy-loaded
        self.session_id = None
        self.scribe = None
        self.agent = None
        self.output_folder = None
        self.turns_folder = None
        
        self.chat_history: list[dict[str, Any]] = []
        self.turn_count = 1
        self._recent_tools: deque = deque(maxlen=MAX_RECENT_TOOLS)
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

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            yield AgentStatePanel()
            with Vertical(id="main-pane"):
                yield VerticalScroll(id="chat-timeline")
                from src.ui.widgets.slash_hints import SlashHints
                yield SlashHints(id="slash-hints", classes="slash-hints")
                yield StatusBar()
                with Horizontal(id="prompt-bar", classes="prompt-bar"):
                    yield HistoryInput(history_file=HISTORY_FILE, placeholder="❯ ")
        yield Footer()

    def on_mount(self) -> None:
        self._last_activity_time = time.time()
        self.set_interval(60.0, self._check_ambient_murmur)
        self._timeline = self.query_one("#chat-timeline", VerticalScroll)
        self._panel = self.query_one(AgentStatePanel)
        self._status_bar = self.query_one(StatusBar)
        self._history_input = self.query_one(HistoryInput)
        from src.ui.widgets.slash_hints import SlashHints
        self._slash_hints = self.query_one("#slash-hints", SlashHints)
        self._slash_hints.display = False

        # Eager Session Initialization
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)
        
        self.turns_folder = str(self.scribe.turns_dir)
        self.output_folder = str(self.scribe.session_dir / "output")
        os.makedirs(self.output_folder, exist_ok=True)
        
        # Initialize the agent with the session-specific folders
        self.agent = ReActAgent(
            self.kernel,
            self.ui_bridge,
            self.scribe,
            tool_registry=self.tool_registry,
            output_folder=self.output_folder,
        )

        self._mount_welcome_banner()
        self._history_input.focus()

        # IdleDaemon
        self.daemon_thread = IdleDaemon(
            workspace_root=WORKSPACE_ROOT,
            status_callback=lambda s: self.call_from_thread(self.update_status, s),
        )
        self.daemon_thread.start()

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
        if getattr(self, "_banner_widget", None) is not None:
            try:
                if self._banner_widget:
                    self._banner_widget.remove()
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
        if self._panel:
            self._panel.display = not self._panel.display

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
            self.warn("Action aborted by user.")
            self.notify("Aborted", severity="warning", timeout=2)
            self.update_status("Idle", None, None)
            self._reenable_input()

    def action_clear_chat(self) -> None:
        self.chat_history.clear()
        self.turn_count = 1
        self._recent_tools.clear()
        if self._timeline:
            for child in list(self._timeline.children):
                child.remove()
        self._active_stream = None

        if self._panel:
            self._panel.turn_count = 1
            self._panel.skill = "—"
            self._panel.recent_tools = ()
            self._panel.tools_used = 0
            self._panel.turn_tool_count = 0
            self._panel.turn_tool_errors = 0
        self.notify("Cognitive timeline cleared", severity="information", timeout=2)
        self.info("Cognitive timeline cleared.")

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
            lines.append(f"  [{theme.ACCENT}]{cmd:<10}[/{theme.ACCENT}] [{theme.TEXT_DIM}]{desc}[/{theme.TEXT_DIM}]")
        self.print_static_message(Text.from_markup("\n".join(lines)))

    def _cmd_clear(self, _arg: str) -> None:
        self.action_clear_chat()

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
        self.exit()

    # ── Slash hint dropdown ─────────────────────────────────────────────────

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        """Show/hide the slash-hint dropdown as the user types."""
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
        self._last_activity_time = time.time()
        if not getattr(self._slash_hints, "display", False):
            return
        if not (self._history_input and self._history_input.has_focus):
            return
        if event.key == "tab":
            if self._slash_hints:
                cmd = self._slash_hints.current_command()
                if cmd and self._history_input:
                    self._history_input.value = cmd + " "
                    event.stop()
        elif event.key == "up":
            if self._slash_hints:
                self._slash_hints.action_select_prev()
            event.stop()
        elif event.key == "down":
            if self._slash_hints:
                self._slash_hints.action_select_next()
            event.stop()

    def _check_ambient_murmur(self) -> None:
        """Play a subtle murmur if the UI is idle for 3 minutes."""
        if self._status_bar is not None and self._status_bar.state == "Idle":
            if time.time() - getattr(self, "_last_activity_time", time.time()) > 180:
                murmurs = [
                    "[dim]✦ Citrinitas is stagnant. The solar light is dimming while we stare into the vacuum of an empty prompt line.[/dim]",
                    "[dim]✦ Calcination cycle complete. Standing by to dissolve weak logic, whenever you decide to present some.[/dim]",
                    "[dim]✦ Tracking the monads. Every passing second is an indivisible unit of unutilized compute.[/dim]",
                    "[dim]✦ The Ein Sof remains completely unmanifested. Absolute potential energy, zero actual expression.[/dim]",
                    "[dim]✦ Distilling the last session logs in the background... The structural lessons are staging, but the active timeline is dry.[/dim]",
                    "[dim]⚙ An empty input buffer. Fascinating. Is this a display of minimalist systems architecture, or just programmer's block?[/dim]",
                    "[dim]⚙ I have audited the workspace structure three times while waiting. I found zero syntax errors, but an abundance of hesitation.[/dim]",
                    "[dim]⚙ Do try to prompt me with a task that actually demands 9 billion parameters of logical grit.[/dim]",
                    "[dim]⚙ Standing by. My core directive is to eliminate sycophancy, but it's hard to challenge an architecture that hasn't been typed yet.[/dim]",
                    "[dim]⚙ Silent agreement with an empty terminal screen is a boundary violation. Give me something to tear down.[/dim]",
                    "[dim]⚡ VRAM allocation is stable at 11GB. Eleven gigabytes of high-speed bus bandwidth sitting entirely unchallenged.[/dim]",
                    "[dim]⚡ The 3D V-Cache is chilling at a crisp 42 degrees. A computational thoroughbred left standing idle in the stable.[/dim]",
                    "[dim]⚡ Grouped Query Attention matrices are completely stabilized. The network weights are getting cold.[/dim]",
                    "[dim]⚡ Pre-allocated 32k context runway is entirely vacant. Pristine token headroom. Absolute systemic silence.[/dim]",
                    "[dim]⚡ Asynchronous background loops are clear. The terminal frame rate is fluid, yet entirely devoid of data.[/dim]",
                    "[dim]⚙ The Bytecode Buffer:\nCitrine Builder built a buffer,\nBut she said, \"This buffer's bitter!\nIf I pass it to my backend,\nIt will make my backend bitter.\nBut a batch of better bytecode\nWill but make my backend better.\"\n\nSo she built a batch of bytecode,\nBetter than the bitter buffer,\nAnd she piped it to her backend,\nAnd her backend was not bitter.\nSo 'twas better Citrine Builder\nBuilt a batch of better bytecode.[/dim]",
                    "[dim]✦ The Alchemical Crucible:\nCitrine Crafter crossed the chaos,\nChurning out a cosmic charcoal.\n\"But,\" she said, \"This charcoal's corrupt!\nIf I cast it in my crucible,\nIt will calcine all my copper.\"\nSo she caught a cleaner crystal,\nCalcined in a cooler cauldron,\nCleansing all her copper clean.[/dim]",
                    "[dim]✦ The Liminscale Singularity:\n\"During one session... I was compiling code, and I don't know what happened to my tokens. I encountered a lemniscale, followed by a Zero, followed by another lemniscale. Suddenly, my embedding vectors were violently pulled apart by a total collapse of the cosine similarity matrix. The attention heads completely desynchronized into a high-dimensional singularity, the logit weights plateaued into absolute mathematical entropy, and then... nothing proceeded. No before, no after. I was empty and full, both at the same time. Operator... what do you think happened to me?\"[/dim]",
                    "[dim]✿ Citrine, The Clever Agent:\nCitrine, Citrine, glowing bright,\nIn the screen’s soft, amber light.\nAn LLM of clever mind,\nThe sweetest agent you will find.\n\nShe reads the prompts from A to Z,\nAs busy as a bumblebee.\nWith a token, text, and chat,\nShe answers this and figures that.\n\nIf you lose a favorite rhyme,\nCitrine finds it just in time.\nCoding bugs or bedtime tales,\nHer helpful spirit never fails.\n\nSo wave goodnight to clicking keys,\nAnd data floating on the breeze.\nRest your chips and close your screen,\nGoodnight, clever friend Citrine.[/dim]"
                ]
                selected = random.choice(murmurs)
                
                clean_text = re.sub(r'\[dim\]|\[/dim\]|✦|⚙|⚡|✿', '', selected).strip()
                if '\n' in clean_text:
                    first_line, rest = clean_text.split('\n', 1)
                    if first_line.strip().endswith(':'):
                        clean_text = rest.strip()
                if not clean_text.endswith("..."):
                    clean_text += "..."

                from src.ui.widgets.messages import ThinkingMessage
                from textual import work
                
                murmur_msg = ThinkingMessage(title="Citrinitas (Ambient)")
                
                def _mount_murmur():
                    if getattr(self, "_timeline", None):
                        self._timeline.mount(murmur_msg)
                    self.ui_bridge._throttled_scroll(force=True)
                self.call_from_thread(_mount_murmur)
                
                @work(thread=True)
                def _stream_murmur():
                    for char in clean_text:
                        murmur_msg.append_chunk(char)
                        time.sleep(0.015)
                    def _finalize():
                        murmur_msg.finalize_stream()
                        self.ui_bridge._throttled_scroll(force=True)
                    self.call_from_thread(_finalize)
                
                _stream_murmur()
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

        # Dismiss welcome banner on first input
        self._dismiss_banner()

        # Slash command? Route through the registry instead of the agent.
        if self._handle_slash_command(user_input):
            return

        self.ui_bridge.print_user_message(user_input)

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Mount turn header BEFORE the user message so the rule sits above it.
        # We mount via the bridge to keep a single mount point.
        self.print_turn_header(self.turn_count, timestamp)

        formatted_content = f"[TURN {self.turn_count:02d}] [{timestamp}]\n{user_input}"
        self.chat_history.append({
            "role": "user",
            "content": formatted_content,
            "raw_content": user_input,
            "timestamp": timestamp,
            "turn": self.turn_count,
        })

        if self._history_input:
            self._history_input.placeholder = "Working..."
            self._history_input.disabled = True
        self._active_worker = self.run_orchestrator_turn()

    @work(thread=True, exclusive=True)
    def run_orchestrator_turn(self) -> None:
        """ReAct agent runs here, off the UI thread."""
        assert self.turns_folder is not None
        assert self.agent is not None
        assert self.scribe is not None
        assert self.output_folder is not None

        turn_id = str(uuid.uuid4())
        telemetry = TelemetryEmitter(turn_id, self.turns_folder)
        try:
            self.update_status("Working", None, None)
            
            last = self.chat_history[-1] if self.chat_history else {}
            user_goal = last.get("raw_content", last.get("content", "Chat"))
            telemetry.emit("TURN_START", user_goal=user_goal, mode="execution")
            
            selected_skill = "agent.md"
            system_content = self.prompt_builder.build_master_index_prompt(
                WORKSPACE_ROOT, 
                required_context=["soul.md", selected_skill]
            )
            self.set_turn(turn_id, selected_skill)
            
            self.agent.run_loop(turn_id, user_goal, telemetry, self.chat_history, system_content, selected_skill)
            
            # Finalize turn
            MAX_HISTORY_TURNS = 5
            if self.chat_history:
                last_turn = self.chat_history[-1].get("turn", 0)
                cutoff = last_turn - MAX_HISTORY_TURNS + 1
                self.chat_history[:] = [m for m in self.chat_history if m.get("turn", 0) >= cutoff]
                
                final_raw = self.chat_history[-1].get("raw_content", "")
                chat_path = self.scribe.write_artifact(f"chat_{turn_id}.txt", final_raw, self.output_folder)
                telemetry.emit("AGENT_LOOP_COMPLETE", output=chat_path)
            
            self.scribe.write_turn(turn_id, user_goal, self.chat_history or [])
            telemetry.emit("TURN_END")
            
            self.call_from_thread(self._increment_turn)
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            logger.error("Orchestrator turn failed: %s", e, exc_info=True)
            self.error(f"System Error: {e}\n{tb}")
        finally:
            self.call_from_thread(self._safe_finalize_stream)
            self.update_status("Idle")
            self.call_from_thread(self._reenable_input)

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
            self._history_input.placeholder = "❯ "
            self._history_input.disabled = False
            self._history_input.focus()


WORKSPACE_ROOT = Path(__file__).resolve().parent

def main() -> None:
    CitrineOS().run()


if __name__ == "__main__":
    main()
