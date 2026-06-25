# Citrine v0.1.0
# src/widgets/messages.py
# Version: 1
# Purpose: Custom Textual widgets for the chat timeline.

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, Horizontal
from textual.widgets import Static, Markdown, Label, Rule
from textual.reactive import reactive
from rich.text import Text
import time
from src.ui import theme


class TurnHeader(Vertical):
    """Subtle horizontal rule with inline turn number + timestamp."""

    def __init__(self, turn_number: int, timestamp: str, **kwargs):
        super().__init__(**kwargs)
        self.turn_number = turn_number
        self.timestamp = timestamp

    def compose(self) -> ComposeResult:
        marker = Text.from_markup(
            f"[{theme.TEXT_DIM}]── [/{theme.TEXT_DIM}]"
            f"[bold {theme.PRIMARY}]TURN {self.turn_number:02d}[/bold {theme.PRIMARY}]"
            f" [{theme.TEXT_DIM}]· {self.timestamp}[/{theme.TEXT_DIM}]"
        )
        yield Static(marker, classes="turn-marker")
        yield Rule(line_style="dashed")


class UserMessage(Vertical):
    def __init__(self, content: str, timestamp: str, **kwargs):
        super().__init__(**kwargs)
        self.content = content
        self.timestamp = timestamp

    def compose(self) -> ComposeResult:
        with Horizontal(classes="msg-header"):
            yield Label("You", classes="msg-author user-author")
            yield Label(self.timestamp, classes="msg-time")
        yield Static(self.content, classes="msg-body user-body", markup=False)


class AgentMessage(Vertical):
    content = reactive("")
    _FLUSH_MS = 100

    def __init__(
        self, content: str = "", title: str = "Agent", style: str = "cyan", **kwargs
    ):
        super().__init__(**kwargs)
        self._initial_content = content
        self.title = title
        self.border_style_class = style
        self._is_finalized = False
        self._chunks = [content] if content else []
        self._pending_writes = [content] if content else []
        self.content = content

    def on_mount(self) -> None:
        self._stream = Markdown.get_stream(self._markdown)
        self._timer = self.set_interval(self._FLUSH_MS / 1000, self._flush)

    def append_chunk(self, chunk: str) -> None:
        self._chunks.append(chunk)
        self._pending_writes.append(chunk)

    async def _flush(self) -> None:
        if self._pending_writes and not self._is_finalized:
            new_text = "".join(self._pending_writes)
            self._pending_writes.clear()
            self.content = "".join(self._chunks)
            if hasattr(self, "_stream"):
                await self._stream.write(new_text)

    def compose(self) -> ComposeResult:
        with Horizontal(classes="msg-header"):
            yield Label(
                self.title,
                classes=f"msg-author agent-author text-{self.border_style_class}",
            )
        self._markdown = Markdown(
            "", classes=f"msg-body agent-body border-{self.border_style_class}"
        )
        yield self._markdown

    def finalize_stream(self) -> None:
        if self._is_finalized:
            return
        self._is_finalized = True
        if hasattr(self, "_timer"):
            self._timer.stop()

        async def _finish():
            if self._pending_writes:
                new_text = "".join(self._pending_writes)
                self._pending_writes.clear()
                if hasattr(self, "_stream"):
                    await self._stream.write(new_text)
            if hasattr(self, "_stream"):
                await self._stream.stop()

        self.run_worker(_finish())
        self.content = "".join(self._chunks)


class ThinkingMessage(Vertical):
    content = reactive("")
    expanded = reactive(True)
    _FLUSH_MS = 100

    can_focus = True

    BINDINGS = [
        Binding("enter", "toggle_expand", "Expand/collapse", show=False),
        Binding("space", "toggle_expand", "Expand/collapse", show=False),
    ]

    def __init__(self, content: str = "", title: str = "Thinking", **kwargs):
        super().__init__(**kwargs)
        self._initial_content = content
        self.title = title
        self._is_finalized = False
        self._dirty = False
        self._start_time = time.monotonic()
        self._live_static = Static(
            self._initial_content,
            classes="msg-body thinking-body border-rule",
            markup=False,
        )
        self._chunks = [content] if content else []
        self.content = content

    def on_mount(self) -> None:
        self._timer = self.set_interval(self._FLUSH_MS / 1000, self._flush)

    def append_chunk(self, chunk: str) -> None:
        self._chunks.append(chunk)
        self._dirty = True

    def _flush(self) -> None:
        if self._dirty and not self._is_finalized:
            self.content = "".join(self._chunks)
            if hasattr(self, "_live_static"):
                self._live_static.update(self.content + " ▊")
            self._dirty = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="msg-header"):
            yield Label("▼", id="thinking-chevron", classes="tool-chevron text-dim")
            yield Label(self.title, classes="msg-author thinking-author text-dim")
            yield Label(
                "(reasoning...)", id="thinking-suffix", classes="msg-suffix text-dim"
            )
        yield self._live_static

    def finalize_stream(self) -> None:
        if self._is_finalized:
            return
        self._is_finalized = True
        if hasattr(self, "_timer"):
            self._timer.stop()
        self.content = "".join(self._chunks)
        if hasattr(self, "_live_static"):
            self._live_static.update(self.content)
        elapsed = time.monotonic() - self._start_time
        chars = len(self.content)
        self.expanded = False
        try:
            self.query_one("#thinking-suffix", Label).update(
                f"({chars} chars · {elapsed:.1f}s)"
            )
        except Exception:
            pass

    def action_toggle_expand(self) -> None:
        if self._is_finalized:
            self.expanded = not self.expanded

    def on_click(self) -> None:
        if self._is_finalized:
            self.expanded = not self.expanded

    def watch_expanded(self, expanded: bool) -> None:
        try:
            chevron = self.query_one("#thinking-chevron", Label)
            chevron.update("▼" if expanded else "▶")
        except Exception:
            pass

        try:
            self._live_static.display = expanded
        except Exception:
            pass


class SystemMessage(Horizontal):
    def __init__(self, content: str, level: str = "info", **kwargs):
        super().__init__(**kwargs)
        self.content = content
        self.level = level

    def compose(self) -> ComposeResult:
        icon = "ℹ"
        if self.level == "error":
            icon = "✖"
        elif self.level == "warning":
            icon = "⚠"
        yield Label(f"{icon}  ", classes=f"sys-icon sys-{self.level}")
        yield Label(self.content, classes=f"sys-text sys-{self.level}-text")


# ─────────────────────────────────────────────────────────────────────────────
# Expandable tool call
# ─────────────────────────────────────────────────────────────────────────────

# Max lines shown in the expanded body. Beyond this we truncate with a hint.
_TOOL_BODY_MAX_LINES = 200


class ToolCallMessage(Vertical):
    """
    One-line tool-call summary that expands to show the full tool output.

    Keyboard:
        Tab to focus, Enter or Space to toggle expand/collapse.
    Mouse:
        Click the header row to toggle.

    The body widget is built lazily (on first expand) so collapsed tool calls
    cost almost nothing.
    """

    can_focus = True
    expanded = reactive(False)

    BINDINGS = [
        Binding("enter", "toggle_expand", "Expand/collapse", show=False),
        Binding("space", "toggle_expand", "Expand/collapse", show=False),
    ]

    def __init__(
        self,
        tool_name: str,
        target: str,
        length: int,
        status: str,
        budget: int | None = None,
        content: str = "",
        duration_ms: int | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.tool_name = tool_name
        self.target = target
        self.length = length
        self.status = status
        self.budget = budget
        self.duration_ms = duration_ms
        self._content = content or ""
        self._body_built = False

    def compose(self) -> ComposeResult:
        is_success = self.status == "success"
        icon = "✓" if is_success else "✗"
        icon_class = "tool-success" if is_success else "tool-error"

        with Horizontal(classes="tool-header"):
            yield Label("▶", id="tool-chevron", classes="tool-chevron text-dim")
            yield Label(icon, classes=f"tool-icon {icon_class}")
            yield Label(self.tool_name, classes="tool-name text-cyan")
            if self.target:
                yield Label(f"({self.target})", classes="tool-target text-yellow")
            if self.duration_ms is not None:
                yield Label(f"({self.duration_ms}ms)", classes="tool-duration text-dim")
            yield Label(f"→ {self.length:,} chars", classes="tool-length text-dim")
            if self.budget is not None:
                yield Label(f"[{self.budget}]", classes="tool-budget text-dim")

    # ── Interaction ─────────────────────────────────────────────────────────

    def action_toggle_expand(self) -> None:
        self.expanded = not self.expanded

    def on_click(self) -> None:
        # Toggle on mouse click anywhere on the widget.
        self.expanded = not self.expanded

    # ── Reactive watcher ────────────────────────────────────────────────────

    def watch_expanded(self, expanded: bool) -> None:
        # Update chevron glyph
        try:
            chevron = self.query_one("#tool-chevron", Label)
            chevron.update("▼" if expanded else "▶")
        except Exception:
            pass

        if expanded:
            self._ensure_body()
            try:
                self.query_one("#tool-body", Static).display = True
            except Exception:
                pass
        else:
            try:
                self.query_one("#tool-body", Static).display = False
            except Exception:
                pass

    def _ensure_body(self) -> None:
        """Build the body widget on first expand; cheap to call repeatedly."""
        if self._body_built:
            return

        from rich.syntax import Syntax
        import json

        body_text = self._format_body()
        renderable = body_text

        if body_text.strip().startswith("{") or body_text.strip().startswith("["):
            try:
                json.loads(body_text)
                renderable = Syntax(
                    body_text,
                    "json",
                    theme="monokai",
                    word_wrap=True,
                    background_color="default",
                )
            except Exception:
                pass
        elif self.tool_name in ("run_command", "send_command_input", "grep_search"):
            renderable = Syntax(
                body_text,
                "bash",
                theme="monokai",
                word_wrap=True,
                background_color="default",
            )
        elif self.tool_name in (
            "view_file",
            "replace_file_content",
            "multi_replace_file_content",
            "write_to_file",
        ):
            # A guess that files are python for the prototype, or just plain text
            renderable = Syntax(
                body_text,
                "python",
                theme="monokai",
                word_wrap=True,
                background_color="default",
            )

        body = Static(renderable, id="tool-body", classes="tool-body", markup=False)
        body.display = False
        self.mount(body)
        self._body_built = True

    def _format_body(self) -> str:
        """Truncate to _TOOL_BODY_MAX_LINES with a footer if needed."""
        if not self._content.strip():
            return "(no output captured)"
        lines = self._content.splitlines()
        if len(lines) <= _TOOL_BODY_MAX_LINES:
            return self._content
        head = "\n".join(lines[:_TOOL_BODY_MAX_LINES])
        omitted = len(lines) - _TOOL_BODY_MAX_LINES
        return f"{head}\n\n… {omitted} more lines (output truncated; full result in tool-result file)"


# ─────────────────────────────────────────────────────────────────────────────
# ToolTerminalWidget
# ─────────────────────────────────────────────────────────────────────────────

from textual.widgets import Collapsible, RichLog
from textual.binding import Binding

class ToolTerminalWidget(Collapsible):
    """An inline, expandable terminal pane nested inside a specific tool call turn."""
    
    def __init__(self, tool_name: str, target: str, **kwargs):
        # The title shows the tool name and target (e.g., "$ run_bash_command -> pip install")
        title = f" 🛠️  {tool_name} {f'({target})' if target else ''}"
        
        # Create the log instance attached to this specific tool execution
        self.terminal_log = RichLog(
            highlight=True,
            markup=True,
            auto_scroll=True,
            max_lines=500,
            classes="inline-terminal"
        )
        super().__init__(self.terminal_log, title=title, collapsed=True, **kwargs)

    def write_line(self, text: str) -> None:
        """Pipes a line of streaming stdout directly into this widget's console log."""
        self.terminal_log.write(text)
