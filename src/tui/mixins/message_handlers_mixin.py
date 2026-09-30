# Citrine v0.5.0
# src/tui/mixins/message_handlers_mixin.py

import time
from typing import TYPE_CHECKING

from rich.markup import escape
from rich.text import Text
from rich.tree import Tree
from textual.css.query import NoMatches
from textual.widgets import Static

from src.tui import theme
from src.tui.widgets.messages import (
    AgentMessage,
    SystemMessage,
    ThinkingMessage,
    ToolTerminalWidget,
    TurnHeader,
    UserMessage,
)
from src.tui.widgets.work_group import WorkGroup

if TYPE_CHECKING:
    from textual.app import App
    BaseClass = App
else:
    BaseClass = object

from src.tui.messages import (
    EndWorkGroup,
    MountTerminal,
    PrepareTurn,
    PrintDirectoryTree,
    PrintSimpleTelemetry,
    PrintStaticMessage,
    PrintTurnHeader,
    PrintUserMessage,
    ReenableInput,
    SetTurn,
    StatusUpdate,
    StreamBegin,
    StreamChunk,
    StreamFinalize,
    SystemNotice,
    TerminalOutput,
    ToolBudgetUpdate,
    ToolCallComplete,
    TurnResponse,
)


class MessageHandlersMixin(BaseClass):
    """Textual message handlers for updating the UI from the worker thread."""

    def _throttled_scroll(self, force: bool = False) -> None:
        if getattr(self, "_user_scrolled_up", False) and not force:
            return
        now = time.monotonic()
        last_scroll = getattr(self, "_last_scroll_time", 0)
        if force or now - last_scroll > 0.25:
            if getattr(self, "_timeline", None):
                self._timeline.scroll_end(animate=False)
            self._last_scroll_time = now

    def _mount_to_work_group_or_timeline(self, widget) -> None:
        """Mount a widget inside the active WorkGroup if one exists, otherwise into the timeline."""
        wg = getattr(self, "_active_work_group", None)
        if wg is not None:
            wg.mount_work_widget(widget)
        elif getattr(self, "_timeline", None):
            self._timeline.mount(widget)

    def on_status_update(self, event: StatusUpdate) -> None:
        status_bar = getattr(self, "_status_bar", None)
        if status_bar and event.state is not None:
            status_bar.state = event.state
        if status_bar and event.tps is not None:
            status_bar.tps = event.tps
        if status_bar and event.ctx_pct is not None:
            status_bar.ctx_pct = event.ctx_pct

    def on_stream_begin(self, event: StreamBegin) -> None:
        active_stream = getattr(self, "_active_stream", None)
        if active_stream is not None:
            if hasattr(active_stream, "finalize_stream"):
                active_stream.finalize_stream()

        if event.kind == "thinking":
            self._active_stream = ThinkingMessage(title=event.title)
        else:
            # Covers "agent", "tool_call", and any future kinds.
            timeline = getattr(self, "_timeline", None)
            if timeline is not None:
                for container in timeline.query(".next-steps-container"):
                    container.remove()
            self._active_stream = AgentMessage(title=event.title, style=event.style)
        self._mount_to_work_group_or_timeline(self._active_stream)
        self._throttled_scroll(force=True)

    def on_stream_chunk(self, event: StreamChunk) -> None:
        stream = getattr(self, "_active_stream", None)
        if stream is not None:
            if hasattr(stream, "append_chunk"):
                stream.append_chunk(event.text)
            elif hasattr(stream, "content"):
                stream.content += event.text
            self._throttled_scroll(force=False)

    def on_stream_finalize(self, event: StreamFinalize) -> None:
        stream = getattr(self, "_active_stream", None)
        if stream is not None:
            if hasattr(stream, "finalize_content"):
                stream.finalize_content()

            if not getattr(stream, "content", "").strip():
                stream.remove()
            elif hasattr(stream, "finalize_stream"):
                stream.finalize_stream()
            self._active_stream = None
            self._throttled_scroll(force=True)

    def on_mount_terminal(self, event: MountTerminal) -> None:
        widget = ToolTerminalWidget(event.tool_name, event.target, id=f"term_{event.tool_call_id}")
        self._mount_to_work_group_or_timeline(widget)
        if hasattr(self, "_active_terminals"):
            self._active_terminals[event.tool_call_id] = widget
        self._throttled_scroll(force=True)

    def on_terminal_output(self, event: TerminalOutput) -> None:
        if hasattr(self, "_active_terminals") and event.tool_call_id in getattr(self, "_active_terminals", {}):
            self._active_terminals[event.tool_call_id].write_line(event.text)

    def on_tool_call_complete(self, event: ToolCallComplete) -> None:
        self._throttled_scroll(force=True)
        if getattr(self, "_status_bar", None):
            self._status_bar.state = "Executing"

        terminals = getattr(self, "_active_terminals", {})
        # Prefer precise tool_call_id lookup; fall back to name-based reverse scan.
        widget = terminals.get(event.tool_call_id) if event.tool_call_id else None
        matched_tid = event.tool_call_id
        if widget is None:
            for _tid, w in reversed(list(terminals.items())):
                if hasattr(w, "_tool_name") and w._tool_name == event.tool_name:
                    widget = w
                    matched_tid = _tid
                    break
        if widget is not None:
            if event.status == "success":
                widget.mark_success()
            else:
                widget.mark_error()
            terminals.pop(matched_tid, None)

        recent_tools = getattr(self, "_recent_tools", None)
        if recent_tools is not None:
            recent_tools.appendleft((event.tool_name, event.status))

        panel = getattr(self, "_panel", None)
        if panel:
            if recent_tools is not None:
                panel.recent_tools = tuple(recent_tools)
            panel.turn_tool_count += 1
            if event.status != "success":
                panel.turn_tool_errors += 1

    def on_tool_budget_update(self, event: ToolBudgetUpdate) -> None:
        panel = getattr(self, "_panel", None)
        if panel:
            panel.tools_used = event.used
            panel.tool_budget = event.total

    def on_system_notice(self, event: SystemNotice) -> None:
        widget = SystemMessage(content=event.text, level=event.level)
        self._mount_to_work_group_or_timeline(widget)
        self._throttled_scroll(force=True)

    def on_turn_response(self, event: TurnResponse) -> None:
        wg = getattr(self, "_active_work_group", None)
        if wg is not None:
            wg.strip_agent_messages(event.content)
            wg.finalize()
        self._active_work_group = None

        timeline = getattr(self, "_timeline", None)
        if timeline is not None:
            for container in timeline.query(".next-steps-container"):
                container.remove()

        pending_steps: list = getattr(self, "_pending_next_steps", [])
        next_steps = event.next_steps
        if next_steps:
            pending_steps = list(next_steps)
        elif pending_steps:
            next_steps = list(pending_steps)
        setattr(self, "_pending_next_steps", pending_steps)

        msg = AgentMessage(content=event.content, title=event.title, style="cyan", next_steps=next_steps)
        if getattr(self, "_timeline", None):
            self._timeline.mount(msg)
        self._throttled_scroll(force=True)

    def on_prepare_turn(self, event: PrepareTurn) -> None:
        wg = WorkGroup(turn_number=event.turn_number)
        self._active_work_group = wg
        # Reset per-turn state to prevent stale data from haunting later turns.
        self._pending_next_steps = []
        if getattr(self, "_timeline", None):
            self._timeline.mount(wg)
        self._throttled_scroll(force=True)

    def on_reenable_input(self, event: ReenableInput) -> None:
        if hasattr(self, "_history_input") and self._history_input:
            self._history_input.disabled = False
            self._history_input.placeholder = "Ask anything… (Shift+Enter for multiline)"
            self._history_input.focus()
        try:
            prompt_bar = self.query_one("#prompt-bar")
            prompt_bar.remove_class("-working")
        except NoMatches:
            pass

    def on_end_work_group(self, event: EndWorkGroup) -> None:
        wg = getattr(self, "_active_work_group", None)
        if wg is not None:
            wg.strip_agent_messages(event.final_content)
            wg.finalize()
        self._active_work_group = None

    def on_print_static_message(self, event: PrintStaticMessage) -> None:
        if getattr(self, "_timeline", None):
            self._timeline.mount(Static(event.content, classes="msg-body"))
        self._throttled_scroll(force=True)

    def on_print_user_message(self, event: PrintUserMessage) -> None:
        if getattr(self, "_timeline", None):
            self._timeline.mount(UserMessage(event.msg, event.timestamp))
        self._throttled_scroll(force=True)

    def on_print_turn_header(self, event: PrintTurnHeader) -> None:
        if getattr(self, "_timeline", None):
            self._timeline.mount(TurnHeader(event.turn_number, event.timestamp))

    def on_print_directory_tree(self, event: PrintDirectoryTree) -> None:
        if (
            event.content == "(empty directory)"
            or event.content.startswith("[ERROR]")
            or "[TRUNCATED]" in event.content
        ):
            return
        tree = Tree(
            Text.from_markup(
                f"[bold {theme.ACCENT}]📁 {escape(event.path)}[/bold {theme.ACCENT}]"
            )
        )
        for line in event.content.split("\n"):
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

        widget = Static(tree, classes="msg-body")
        self._mount_to_work_group_or_timeline(widget)
        self._throttled_scroll(force=True)

    def on_print_simple_telemetry(self, event: PrintSimpleTelemetry) -> None:
        from src.core.telemetry import calculate_metrics
        metrics = calculate_metrics(
            event.telemetry.get("duration", 0.0),
            event.telemetry.get("prompt_tokens", 0),
            event.telemetry.get("completion_tokens", 0),
            event.telemetry.get("context_limit", 0),
        )
        status_bar = getattr(self, "_status_bar", None)
        if status_bar:
            status_bar.tps = metrics.get("tps", 0.0)
            status_bar.ctx_pct = metrics.get("context_filled_pct", 0.0)

    def on_set_turn(self, event: SetTurn) -> None:
        panel = getattr(self, "_panel", None)
        if panel:
            if event.skill in ("workflows.md", "agent.md", ""):
                panel.skill = "—"
            else:
                panel.skill = event.skill
            panel.turn_count = getattr(self, "turn_count", 1)
            panel.turn_tool_count = 0
            panel.turn_tool_errors = 0
