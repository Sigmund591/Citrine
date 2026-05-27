# Citrine v0.0.7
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
from textual.widgets import Footer, TextArea
from textual import work

import uuid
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
from src.agents.agent_loop import ReActAgent
from src.ui.widgets.agent_panel import AgentStatePanel
from src.ui.widgets.history_input import HistoryInput
from src.ui.widgets.status_bar import StatusBar
from src.ui.widgets.banner import create_banner_widget
from src.ui.bridge import UIBridgeMixin
from src.ui.widgets.slash_hints import SlashHints
from src.ui.widgets.messages import ThinkingMessage

logger = logging.getLogger("citrine.tui")

HISTORY_FILE = Path.home() / ".citrine_prompt_history"
MAX_RECENT_TOOLS = 8

CITRINE_INSTALL_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = Path.cwd().resolve()

def _generate_local_index(workspace_root: Path, install_dir: Path) -> None:
    """Scan the local workspace and create an INDEX.md to orient the model on boot."""
    if workspace_root == install_dir:
        return
        
    citrine_dir = workspace_root / ".citrine"
    citrine_dir.mkdir(parents=True, exist_ok=True)
    index_path = citrine_dir / "INDEX.md"
    
    ignore_dirs = {".git", "node_modules", ".citrine", "__pycache__", "venv", ".venv"}
    
    lines = ["# LOCAL PROJECT FILE TREE\n", "```text", f"{workspace_root.name}/"]
    
    def _scan(directory: Path, prefix: str = ""):
        try:
            items = sorted(list(directory.iterdir()), key=lambda x: (not x.is_dir(), x.name))
            filtered = [item for item in items if item.name not in ignore_dirs and not item.name.startswith(".")]
        except PermissionError:
            return
            
        for i, item in enumerate(filtered):
            is_last = i == len(filtered) - 1
            connector = "└── " if is_last else "├── "
            if item.is_dir():
                lines.append(f"{prefix}{connector}{item.name}/")
                _scan(item, prefix + ("    " if is_last else "│   "))
            else:
                lines.append(f"{prefix}{connector}{item.name}")
                
    _scan(workspace_root)
    lines.append("```")
    
    try:
        index_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to write auto-globbed INDEX.md: {e}")

def _update_master_index(install_dir: Path, workspace_root: Path) -> None:
    """Maintain a global list of known workspaces in the Citrine installation directory."""
    master_index_path = install_dir / ".citrine" / "MASTER_INDEX.md"
    master_index_path.parent.mkdir(parents=True, exist_ok=True)
    
    known_workspaces = set()
    if master_index_path.exists():
        try:
            content = master_index_path.read_text(encoding="utf-8")
            for line in content.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    known_workspaces.add(line)
        except OSError:
            pass
            
    known_workspaces.add(str(workspace_root))
    
    lines = ["# GLOBAL WORKSPACE REGISTRY\n"]
    for ws in sorted(list(known_workspaces)):
        lines.append(ws)
        
    try:
        master_index_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to update MASTER_INDEX.md: {e}")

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

        self.tool_executor = ToolExecutor(WORKSPACE_ROOT, CITRINE_INSTALL_DIR, kernel=self.kernel)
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

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            yield AgentStatePanel()
            with Vertical(id="main-pane"):
                yield VerticalScroll(id="chat-timeline")
                yield SlashHints(id="slash-hints", classes="slash-hints")
                yield StatusBar()
                with Horizontal(id="prompt-bar", classes="prompt-bar"):
                    yield HistoryInput(history_file=HISTORY_FILE, placeholder="❯ ")
        yield Footer()

    def _ensure_critical_system_files(self) -> None:
        import shutil
        install_citrine_dir = CITRINE_INSTALL_DIR / ".citrine"
        backup_dir = install_citrine_dir / ".sys_backup"
        
        critical_items = [
            "config.yaml",
            "murmurs.yaml",
            "prompts",
            "memory"
        ]
        
        # 1. Restore missing items from backup
        if backup_dir.exists():
            for item in critical_items:
                target_path = install_citrine_dir / item
                backup_path = backup_dir / item
                if backup_path.exists() and not target_path.exists():
                    try:
                        if backup_path.is_dir():
                            shutil.copytree(backup_path, target_path)
                        else:
                            shutil.copy2(backup_path, target_path)
                    except Exception as e:
                        logger.error(f"Failed to restore {item}: {e}")
                        
        # 2. Update backups from current items
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            for item in critical_items:
                target_path = install_citrine_dir / item
                backup_path = backup_dir / item
                if target_path.exists():
                    if target_path.is_dir():
                        if backup_path.exists():
                            shutil.rmtree(backup_path)
                        shutil.copytree(target_path, backup_path)
                    else:
                        shutil.copy2(target_path, backup_path)
        except Exception as e:
            logger.error(f"Failed to backup critical files: {e}")

    async def on_mount(self) -> None:
        self._ensure_critical_system_files()
        _generate_local_index(WORKSPACE_ROOT, CITRINE_INSTALL_DIR)
        _update_master_index(CITRINE_INSTALL_DIR, WORKSPACE_ROOT)
        self._last_activity_time = time.time()
        self.set_interval(60.0, self._check_ambient_murmur)
        self._timeline = self.query_one("#chat-timeline", VerticalScroll)
        self._panel = self.query_one(AgentStatePanel)
        self._status_bar = self.query_one(StatusBar)
        self._history_input = self.query_one(HistoryInput)
        self._slash_hints = self.query_one("#slash-hints", SlashHints)
        self._slash_hints.display = False

        # Eager Session Initialization
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scribe = MemoryScribe(WORKSPACE_ROOT, self.session_id)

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
        self._history_input.focus()

        # Start MCP connection in the background to prevent startup blocking
        self._start_mcp_client()

        # IdleDaemon
        self.daemon_thread = IdleDaemon(
            workspace_root=WORKSPACE_ROOT,
            install_dir=CITRINE_INSTALL_DIR,
            check_interval=10,
            status_callback=lambda s: self.call_from_thread(self.update_status, s),
        )
        self.daemon_thread.start()

    async def on_unmount(self) -> None:
        if hasattr(self, "mcp_client_manager") and self.mcp_client_manager:
            await self.mcp_client_manager.stop()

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
            lines.append(
                f"  [{theme.ACCENT}]{cmd:<10}[/{theme.ACCENT}] [{theme.TEXT_DIM}]{desc}[/{theme.TEXT_DIM}]"
            )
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
        self.update_status("Summarizing session before exit...", None, None)
        self._summarize_and_exit()

    @work(exclusive=True)
    async def _summarize_and_exit(self) -> None:
        try:
            if self.scribe is not None:
                from src.core.schemas import KernelRequest

                history_text = self.scribe.get_session_chronology()
                if not history_text or history_text == "No turns recorded.":
                    if self.chat_history:
                        history_text = self.scribe._format_chat_history(self.chat_history)
                    else:
                        history_text = "No history available."

                # Safeguard: truncate characters if history is excessively large
                if len(history_text) > 60000:
                    history_text = "... (earlier turns omitted) ...\n" + history_text[-60000:]

                prompt = "Summarize the key events, goals, and findings from this session into a concise scratchpad log. Output ONLY the markdown text for the scratchpad."

                request = KernelRequest(
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": history_text},
                    ],
                    model=self.agent.synthesizer_model
                    if self.agent
                    else self.kernel.config.get("model", "gpt-4o"),
                    max_output_tokens=2000,
                    context_window=16384,
                    temperature=0.3,
                )

                response = await self.kernel.generate(request)
                summary_text = response.text.strip() if response and response.text else ""
                
                # Fallback: if generation returns empty or fails, write raw chronology to prevent 0-byte file
                if not summary_text:
                    summary_text = f"# Session Summary\n\n(Warning: Summary generation returned an empty response. Falling back to the raw chronology below.)\n\n{history_text}"

                scratchpad_file = self.scribe.session_dir / "session_summary.md"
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

    def on_mouse_scroll_down(self, event) -> None:
        self._last_activity_time = time.time()

    def on_mouse_scroll_up(self, event) -> None:
        self._last_activity_time = time.time()

    def _check_ambient_murmur(self) -> None:
        """Play a subtle murmur if the UI is idle for 3 minutes."""
        if os.environ.get("CITRINE_MURMUR_ENABLED", "false").lower() != "true":
            return

        if self._status_bar is not None and self._status_bar.state == "Idle":
            if time.time() - getattr(self, "_last_activity_time", time.time()) > 180:
                murmurs = []
                try:
                    import yaml

                    murmurs_file = CITRINE_INSTALL_DIR / ".citrine" / "murmurs.yaml"
                    if murmurs_file.exists():
                        with open(murmurs_file, "r", encoding="utf-8") as f:
                            data = yaml.safe_load(f)
                            if data and isinstance(data, dict) and "murmurs" in data:
                                murmurs = data["murmurs"]
                except Exception as e:
                    logger.error(f"Failed to load murmurs.yaml: {e}")

                if not murmurs:
                    murmurs = ["[dim]✦ Citrinitas is stagnant.[/dim]"]
                selected = random.choice(murmurs)

                clean_text = re.sub(r"\[dim\]|\[/dim\]|✦|⚙|⚡|✿", "", selected).strip()
                if "\n" in clean_text:
                    first_line, rest = clean_text.split("\n", 1)
                    if first_line.strip().endswith(":"):
                        clean_text = rest.strip()
                if not clean_text.endswith("..."):
                    clean_text += "..."

                murmur_msg = ThinkingMessage(
                    content=clean_text, title="Citrinitas (Ambient)"
                )

                # We are in the main UI thread (via set_interval), so just mount it directly
                if self._timeline is not None:
                    self._timeline.mount(murmur_msg)
                murmur_msg.finalize_stream()
                self.ui_bridge._throttled_scroll(force=True)

                if os.environ.get("CITRINE_MURMUR_TTS", "false").lower() == "true":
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
        """ReAct agent runs here natively in the async event loop."""
        assert self.turns_folder is not None
        assert self.agent is not None
        assert self.scribe is not None

        turn_id = str(uuid.uuid4())

        turn_dir = self.scribe.create_turn_context(turn_id)
        self.tool_executor.session_dir = turn_dir / "tool_results"
        self.agent.output_folder = str(turn_dir / "Artifacts")

        telemetry = TelemetryEmitter(turn_id, str(turn_dir))
        try:
            self.update_status("Working", None, None)

            last = self.chat_history[-1] if self.chat_history else {}
            user_goal = str(last.get("raw_content", last.get("content", "Chat")))
            telemetry.emit("TURN_START", user_goal=user_goal, mode="execution")

            system_content = self.prompt_builder.build_master_index_prompt(
                WORKSPACE_ROOT, CITRINE_INSTALL_DIR, required_context=[]
            )

            # Level 3: Semantic Auto-Injection
            if len(user_goal) > 5 and self.tool_executor.semantic_manager is not None:
                self.tool_executor.semantic_manager.sync_index()
                semantic_results = self.tool_executor.semantic_manager.search(
                    user_goal, top_k=3
                )
                if not semantic_results.startswith(
                    "Error"
                ) and not semantic_results.startswith("No semantic results"):
                    if (
                        self.chat_history
                        and self.chat_history[-1].get("role") == "user"
                    ):
                        self.chat_history[-1]["content"] += (
                            f"\n\n<semantic_memory_injection>\n{semantic_results}\n</semantic_memory_injection>\n"
                        )
                        self.chat_history[-1].pop("_tokens", None)

            self.set_turn(turn_id, "")

            await self.agent.run_loop(
                turn_id,
                user_goal,
                telemetry,
                self.chat_history,
                system_content,
            )

            # Finalize turn
            MAX_HISTORY_TURNS = 5
            if self.chat_history:
                last_turn = self.chat_history[-1].get("turn", 0)
                cutoff = last_turn - MAX_HISTORY_TURNS + 1
                self.chat_history[:] = [
                    m for m in self.chat_history if m.get("turn", 0) >= cutoff
                ]

                final_raw = self.chat_history[-1].get("raw_content", "")
                chat_path = self.scribe.write_artifact(
                    f"chat_{turn_id}.txt", final_raw, self.agent.output_folder
                )
                telemetry.emit("AGENT_LOOP_COMPLETE", output=chat_path)

            self.scribe.write_turn(
                turn_dir, turn_id, user_goal, self.chat_history or []
            )
            telemetry.emit("TURN_END")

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
            self._history_input.placeholder = "❯ "
            self._history_input.disabled = False
            self._history_input.focus()



def main() -> None:
    CitrineOS().run()


if __name__ == "__main__":
    main()
