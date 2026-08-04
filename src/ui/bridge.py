# Citrine v0.2.0
# src/ui/bridge.py
# Purpose: UI Bridge Mixin — thread-safe UI update routing from the agent
#          worker thread to the Textual event loop.
#
# Owns:
#   - Thread-safe updates to the Textual UI.
#   - `self.ui._invoke()` execution routing from background threads.
#   - Work group lifecycle (open, close, collapse) — managed internally,
#     not exposed to the agent layer.
#   - Turn presentation logic: how to render a final response after
#     closing intermediate work containers.
#
# Does NOT own:
#   - The actual visual layout or styling of widgets (agent_panel, etc.).
#   - Agent reasoning or tool execution.

import time
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from textual.app import App

    BaseClass = App
else:
    BaseClass = object

from datetime import datetime
from textual.widgets import Static
from rich.text import Text
from rich.tree import Tree
from rich.markup import escape
from src.ui import theme
from src.ui.widgets.messages import (
    UserMessage,
    AgentMessage,
    ThinkingMessage,
    SystemMessage,
    TurnHeader,
    ToolTerminalWidget,
)
from src.ui.widgets.work_group import WorkGroup




class UIBridgeMixin(BaseClass):
    """
    Mixin for the main App that provides thread-safe UI updates for the orchestrator.
    Requires the App to have:
      - `_timeline` (VerticalScroll)
      - `_panel` (AgentStatePanel)
      - `_status_bar` (StatusBar)
      - `call_from_thread` method (from textual App)
    """

    _timeline: Any
    _panel: Any
    _status_bar: Any
    _active_stream: Any
    _user_scrolled_up: bool
    _last_scroll_time: float
    _recent_tools: Any
    turn_count: int
    _main_thread_id: Any
    _active_terminals: dict[str, Any]
    _active_work_group: Any
    _agent_streamed_to_timeline: bool

    def _invoke(self, func, *args, **kwargs):
        if threading.get_ident() == getattr(self, "_main_thread_id", None):
            func(*args, **kwargs)
        else:
            self.call_from_thread(func, *args, **kwargs)

    def _throttled_scroll(self, force: bool = False) -> None:
        if getattr(self, "_user_scrolled_up", False) and not force:
            return
        now = time.monotonic()
        last_scroll = getattr(self, "_last_scroll_time", 0)
        if force or now - last_scroll > 0.25:
            if getattr(self, "_timeline", None):
                self._timeline.scroll_end(animate=False)
            self._last_scroll_time = now

    # ── Work group lifecycle (private — agent layer uses prepare_turn / present_turn_response) ──

    def _begin_work_group(self, turn_number: int = 0) -> None:
        """Open a new collapsible WorkGroup for the current turn's intermediate work."""
        def _do():
            wg = WorkGroup(turn_number=turn_number)
            self._active_work_group = wg
            if getattr(self, "_timeline", None):
                self._timeline.mount(wg)
            self._throttled_scroll(force=True)
        self._invoke(_do)

    def _end_work_group(self, final_content: str = "") -> None:
        """Finalize and collapse the current WorkGroup."""
        def _do():
            wg = getattr(self, "_active_work_group", None)
            if wg is not None:
                wg.strip_agent_messages(final_content)
                wg.finalize()
            self._active_work_group = None
        self._invoke(_do)

    def _mount_agent_response(self, content: str, title: str = "Agent", next_steps: list[str] | None = None) -> None:
        """Mount a fully-rendered AgentMessage directly on the timeline.
        
        Used after _end_work_group() to place the final response outside the
        collapsed group without the flash-then-restream visual artifact.
        """
        def _do():
            nonlocal next_steps
            # Remove any lingering next-steps containers from previous messages
            timeline = getattr(self, "_timeline", None)
            if timeline is not None:
                for container in timeline.query(".next-steps-container"):
                    container.remove()

            pending_steps = getattr(self, "_pending_next_steps", [])
            
            # If agent provided new steps, overwrite the pending list
            if next_steps:
                pending_steps = next_steps.copy()
            # If agent didn't provide new steps, carry forward the pending ones
            elif pending_steps:
                next_steps = pending_steps.copy()
                
            setattr(self, "_pending_next_steps", pending_steps)

            msg = AgentMessage(content=content, title=title, style="cyan", next_steps=next_steps)
            if getattr(self, "_timeline", None):
                self._timeline.mount(msg)
            self._throttled_scroll(force=True)
        self._invoke(_do)

    # ── Semantic turn lifecycle (public API for the agent layer) ──────────

    def prepare_turn(self, turn_number: int = 0) -> None:
        """Signal the start of a new turn's work phase.

        Opens the work group container for intermediate widgets.
        """
        self._agent_streamed_to_timeline = False
        self._begin_work_group(turn_number=turn_number)

    def present_turn_response(self, content: str, title: str = "Agent", next_steps: list[str] | None = None) -> None:
        """Signal the end of a turn with a final response to display.

        Closes the work group and mounts a pre-rendered response widget.

        Both operations run inside a single _invoke callback to avoid two
        sequential call_from_thread round-trips that would block the worker
        thread and starve the event loop between them.
        """
        def _do():
            # Phase 1: finalize work group (inlined from _end_work_group)
            wg = getattr(self, "_active_work_group", None)
            if wg is not None:
                wg.strip_agent_messages(content)
                wg.finalize()
            self._active_work_group = None

            # Phase 2: mount the response (inlined from _mount_agent_response)
            nonlocal next_steps
            timeline = getattr(self, "_timeline", None)
            if timeline is not None:
                for container in timeline.query(".next-steps-container"):
                    container.remove()

            pending_steps = getattr(self, "_pending_next_steps", [])
            if next_steps:
                pending_steps = next_steps.copy()
            elif pending_steps:
                next_steps = pending_steps.copy()
            setattr(self, "_pending_next_steps", pending_steps)

            msg = AgentMessage(content=content, title=title, style="cyan", next_steps=next_steps)
            if getattr(self, "_timeline", None):
                self._timeline.mount(msg)
            self._throttled_scroll(force=True)

        self._invoke(_do)

    # ── Backward-compatible public aliases (for direct callers like error handling) ──

    def begin_work_group(self, turn_number: int = 0) -> None:
        """Public alias — used by exception handlers in agent_loop that need
        to close work groups on crash recovery."""
        self._begin_work_group(turn_number=turn_number)

    def end_work_group(self) -> None:
        """Public alias — used by exception handlers in agent_loop that need
        to close work groups on crash recovery."""
        self._end_work_group()

    def mount_agent_response(self, content: str, title: str = "Agent", next_steps: list[str] | None = None, fake_stream_chunk_size: int = 0) -> None:
        """Backward-compatible alias — routes to _mount_agent_response.
        
        The fake_stream_chunk_size parameter is accepted but ignored; the
        AgentMessage widget now uses a CSS fade-in for pre-rendered content.
        """
        self._mount_agent_response(content, title=title, next_steps=next_steps)

    def _mount_to_work_group_or_timeline(self, widget) -> None:
        """Mount a widget inside the active WorkGroup if one exists, otherwise into the timeline."""
        wg = getattr(self, "_active_work_group", None)
        if wg is not None:
            wg.mount_work_widget(widget)
        elif getattr(self, "_timeline", None):
            self._timeline.mount(widget)

    def _mount_system_msg(self, msg: str, level: str) -> None:
        def _do():
            widget = SystemMessage(content=msg, level=level)
            self._mount_to_work_group_or_timeline(widget)
            self._throttled_scroll(force=True)

        self._invoke(_do)

    def info(self, msg: str) -> None:
        self._mount_system_msg(msg, "info")

    def error(self, msg: str) -> None:
        self._mount_system_msg(msg, "error")

    def warn(self, msg: str) -> None:
        self._mount_system_msg(msg, "warning")

    def print_debug(self, msg: str) -> None:
        self._mount_system_msg(msg, "debug")

    def print_static_message(self, content) -> None:
        def _do():
            if getattr(self, "_timeline", None):
                self._timeline.mount(Static(content, classes="msg-body"))
            self._throttled_scroll(force=True)

        self._invoke(_do)

    def print_user_message(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")

        def _do():
            if getattr(self, "_timeline", None):
                self._timeline.mount(UserMessage(msg, ts))
            self._throttled_scroll(force=True)

        self._invoke(_do)

    def print_turn_header(self, turn_number: int, timestamp: str) -> None:
        def _do():
            if getattr(self, "_timeline", None):
                self._timeline.mount(TurnHeader(turn_number, timestamp))

        self._invoke(_do)

    def stream_begin(
        self, title: str, kind: str = "agent", style: str = "accent"
    ) -> None:
        def _do():
            # Finalize the old stream before starting a new one
            if getattr(self, "_active_stream", None) is not None:
                if hasattr(self._active_stream, "finalize_stream"):
                    self._active_stream.finalize_stream()

            if kind == "agent":
                # Remove lingering next-steps buttons from previous turns
                timeline = getattr(self, "_timeline", None)
                if timeline is not None:
                    for container in timeline.query(".next-steps-container"):
                        container.remove()

                # Mount intermediate chatty text inside the WorkGroup to preserve chronology
                self._active_stream = AgentMessage(title=title, style=style)
                self._mount_to_work_group_or_timeline(self._active_stream)
            elif kind == "thinking":
                self._active_stream = ThinkingMessage(title=title)
                self._mount_to_work_group_or_timeline(self._active_stream)
            else:
                self._active_stream = AgentMessage(title=title, style=style)
                self._mount_to_work_group_or_timeline(self._active_stream)
            self._throttled_scroll(force=True)

        self._invoke(_do)

    def stream_chunk(self, chunk: str) -> None:
        def _do():
            stream = getattr(self, "_active_stream", None)
            if stream is not None:
                if hasattr(stream, "append_chunk"):
                    stream.append_chunk(chunk)
                else:
                    stream.content += chunk
                self._throttled_scroll(force=False)

        self._invoke(_do)

    def stream_finalize(self) -> None:
        def _do():
            stream = getattr(self, "_active_stream", None)
            if stream is not None:
                # Force sync of chunks to handle extremely fast generations
                if hasattr(stream, "_chunks"):
                    stream.content = "".join(stream._chunks)

                if not getattr(stream, "content", "").strip():
                    stream.remove()
                elif hasattr(stream, "finalize_stream"):
                    stream.finalize_stream()
                self._active_stream = None
                self._throttled_scroll(force=True)

        self._invoke(_do)

    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        """Mounts a new expandable terminal widget into the active work group or timeline."""
        def _do():
            widget = ToolTerminalWidget(tool_name, target, id=f"term_{tool_call_id}")
            self._mount_to_work_group_or_timeline(widget)
            if hasattr(self, "_active_terminals"):
                self._active_terminals[tool_call_id] = widget
            self._throttled_scroll(force=True)
        self._invoke(_do)
    
    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        """Streams a chunk of stdout directly to the designated tool panel instance."""
        def _do():
            if hasattr(self, "_active_terminals") and tool_call_id in getattr(self, "_active_terminals", {}):
                self._active_terminals[tool_call_id].write_line(text)
        self._invoke(_do)

    def print_tool_call(
        self,
        tool_name: str,
        target: str,
        status: str = "success",
    ) -> None:
        def _do():
            # Tool call widgets are created by create_streaming_terminal(), not here.
            self._throttled_scroll(force=True)
            if getattr(self, "_status_bar", None):
                self._status_bar.state = "Executing"

            # Mark the most recent matching terminal widget with success/error badge
            terminals = getattr(self, "_active_terminals", {})
            for _tid, widget in reversed(list(terminals.items())):
                if hasattr(widget, "_tool_name") and widget._tool_name == tool_name:
                    if status == "success":
                        widget.mark_success()
                    else:
                        widget.mark_error()
                    break

            # Use getattr with default to avoid errors
            recent_tools = getattr(self, "_recent_tools", None)
            if recent_tools is not None:
                recent_tools.appendleft((tool_name, status))

            panel = getattr(self, "_panel", None)
            if panel:
                if recent_tools is not None:
                    panel.recent_tools = tuple(recent_tools)
                panel.turn_tool_count += 1
                if status != "success":
                    panel.turn_tool_errors += 1

        self._invoke(_do)

    def print_directory_tree(self, path: str, content: str) -> None:
        if (
            content == "(empty directory)"
            or content.startswith("[ERROR]")
            or "[TRUNCATED]" in content
        ):
            return
        tree = Tree(
            Text.from_markup(
                f"[bold {theme.ACCENT}]📁 {escape(path)}[/bold {theme.ACCENT}]"
            )
        )
        for line in content.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.endswith("/"):
                tree.add(
                    Text.from_markup(f"[bold {theme.ACCENT}]📁 {escape(line[:-1])}[/bold {theme.ACCENT}]")
                )
            else:
                tree.add(
                    Text.from_markup(
                        f"[{theme.TEXT_DIM}]📄 {escape(line)}[/{theme.TEXT_DIM}]"
                    )
                )

        def _do():
            widget = Static(tree, classes="msg-body")
            self._mount_to_work_group_or_timeline(widget)
            self._throttled_scroll(force=True)

        self._invoke(_do)

    def print_simple_telemetry(self, telemetry: dict) -> None:
        from src.core.telemetry import calculate_metrics

        metrics = calculate_metrics(
            telemetry.get("duration", 0.0),
            telemetry.get("prompt_tokens", 0),
            telemetry.get("completion_tokens", 0),
            telemetry.get("context_limit", 0),
        )

        def _do():
            status_bar = getattr(self, "_status_bar", None)
            if status_bar:
                status_bar.tps = metrics.get("tps", 0.0)
                status_bar.ctx_pct = metrics.get("context_filled_pct", 0.0)

        self._invoke(_do)

    def status(self, msg: str):
        class _StatusContext:
            def __init__(self, ui, msg):
                self.ui = ui
                self.msg = msg
                self.prev_state = "Idle"

            def __enter__(self):
                def _do():
                    status_bar = getattr(self.ui, "_status_bar", None)
                    if status_bar:
                        # Capture on the UI thread so __exit__ restores
                        # whatever state this context actually replaced
                        # (e.g. a daemon's "Dreaming") instead of forcing Idle.
                        self.prev_state = status_bar.state
                        status_bar.state = self.msg.strip() or "Working"

                self.ui._invoke(_do)
                return self

            def __exit__(self, *args):
                def _do():
                    status_bar = getattr(self.ui, "_status_bar", None)
                    if status_bar:
                        status_bar.state = self.prev_state

                self.ui._invoke(_do)
                return False

        return _StatusContext(self, msg)

    def update_status(self, state=None, tps=None, ctx_pct=None) -> None:
        def _do():
            status_bar = getattr(self, "_status_bar", None)
            if status_bar and state is not None:
                status_bar.state = state
            if status_bar and tps is not None:
                status_bar.tps = tps
            if status_bar and ctx_pct is not None:
                status_bar.ctx_pct = ctx_pct

        self._invoke(_do)

    def set_turn(self, turn_id: str, skill: str) -> None:
        def _do():
            panel = getattr(self, "_panel", None)
            if panel:
                # If the skill is the default workflow wrapper, render empty
                if skill in ("workflows.md", "agent.md", ""):
                    panel.skill = "—"
                else:
                    panel.skill = skill
                panel.turn_count = getattr(self, "turn_count", 1)
                panel.turn_tool_count = 0
                panel.turn_tool_errors = 0

        self._invoke(_do)

    def update_tool_budget(self, used: int, total: int) -> None:
        def _do():
            panel = getattr(self, "_panel", None)
            if panel:
                panel.tools_used = used
                panel.tool_budget = total

        self._invoke(_do)
