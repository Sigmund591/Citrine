# Citrine v0.2.0
# src/ui/widgets/messages.py
# Purpose: Custom Textual widgets for the chat timeline — user, agent,
#          thinking, system messages, turn headers, and tool terminals.
#          v4: Unified rendering — removed fake streaming, two clean modes
#          (live streaming vs. pre-rendered with fade-in).
#
# Owns:
#   - UserMessage, AgentMessage, ThinkingMessage, SystemMessage widgets.
#   - TurnHeader separator widget.
#   - ToolCallMessage (expandable tool result) and ToolTerminalWidget.
#   - Streaming lifecycle: append_chunk(), _flush(), finalize_stream().
#
# Does NOT own:
#   - Work group container (work_group.py).
#   - Bridge orchestration or mounting decisions (bridge.py).
#   - Theme tokens (imports from theme.py).

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, Horizontal
from textual.widgets import Static, Markdown, Label, Collapsible, RichLog, Button, Rule
from textual.reactive import reactive
import time
from src.ui import theme


class TurnHeader(Vertical):
    """Visual separator between conversation turns with turn number and timestamp."""

    def __init__(self, turn_number: int, timestamp: str, **kwargs):
        super().__init__(**kwargs)
        self.turn_number = turn_number
        self.timestamp = timestamp

    def compose(self) -> ComposeResult:
        yield Rule(line_style="heavy", classes="turn-rule")
        yield Label(
            f"[bold {theme.PRIMARY}]{theme.ICON_TURN} Turn {self.turn_number:02d}[/bold {theme.PRIMARY}]"
            f"  [{theme.TEXT_DIM}]{self.timestamp}[/{theme.TEXT_DIM}]",
            classes="turn-label",
        )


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
    """Agent response widget with two rendering modes:

    1. **Streaming mode** — created empty, fed chunks via ``append_chunk()``
       during live generation. Each chunk is written directly to the
       Markdown stream with no batching timer.
    2. **Pre-rendered mode** — created with full ``content`` upfront.
       The entire text is written to Markdown in one shot with a
       CSS fade-in animation.

    The TUI bridge decides which mode to use; the agent layer never
    specifies rendering details.
    """

    def __init__(
        self, content: str = "", title: str = "Agent", style: str = "cyan", next_steps: list[str] | None = None, **kwargs
    ):
        super().__init__(**kwargs)
        self._initial_content = content
        self.title = title
        self.border_style_class = style
        self.next_steps = next_steps or []
        self._is_finalized = False
        self._is_prerendered = bool(content)

        self._chunks = [content] if content else []
        self._final_content = content

    def on_mount(self) -> None:
        self._stream = Markdown.get_stream(self._markdown)

        if self._is_prerendered:
            self.styles.opacity = 0.0
            self.styles.animate("opacity", 1.0, duration=0.3)
            # Write pre-rendered content in paragraph-sized chunks so the
            # event loop stays responsive during large Markdown parses.
            if self._initial_content:
                async def _write_initial():
                    import asyncio
                    # Split on double-newlines (paragraph boundaries) to produce
                    # natural Markdown blocks.  Each chunk is written and then we
                    # yield so the UI can process input events between them.
                    parts = self._initial_content.split("\n\n")
                    for i, part in enumerate(parts):
                        if getattr(self._stream, "_stopped", False):
                            break
                        segment = part if i == len(parts) - 1 else part + "\n\n"
                        try:
                            await self._stream.write(segment)
                        except RuntimeError:
                            break
                        await asyncio.sleep(0)
                    
                    if not getattr(self._stream, "_stopped", False):
                        try:
                            await self._stream.stop()
                        except Exception:
                            pass

                self.call_later(_write_initial)

    def append_chunk(self, chunk: str) -> None:
        self._chunks.append(chunk)
        if hasattr(self, "_stream") and not self._is_finalized:
            async def _write():
                await self._stream.write(chunk)
            self.call_later(_write)

    @property
    def content(self) -> str:
        """Backward-compatible accessor. Returns finalized content or empty string."""
        return self._final_content

    @content.setter
    def content(self, value: str) -> None:
        """Allows external code (e.g. bridge.py) to set content directly."""
        self._final_content = value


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
        if self.next_steps:
            with Vertical(classes="next-steps-container"):
                for step in self.next_steps:
                    yield Button(f"→ {step}", classes="next-step-button")

    def finalize_stream(self) -> None:
        if self._is_finalized:
            return
        self._is_finalized = True
        self._final_content = "".join(self._chunks)

        if hasattr(self, "_stream"):
            if not self._is_prerendered:
                async def _stop():
                    try:
                        await self._stream.stop()
                    except Exception:
                        pass
                self.run_worker(_stop())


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

    async def _flush(self) -> None:
        if self._dirty and not self._is_finalized:
            self.content = "".join(self._chunks)
            if hasattr(self, "_live_static"):
                self._live_static.update(self.content + " ▊")
            self._dirty = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="msg-header"):
            yield Label("▼", id="thinking-chevron", classes="tool-chevron text-dim")
            yield Label(
                f"[{theme.THINKING}]{theme.ICON_THINKING}[/{theme.THINKING}] {self.title}",
                classes="msg-author thinking-author text-dim",
            )
            yield Label(
                f"[{theme.TEXT_DIM}](reasoning...)[/{theme.TEXT_DIM}]",
                id="thinking-suffix",
                classes="msg-suffix",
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
                f"[{theme.TEXT_DIM}]({chars:,} chars · {elapsed:.1f}s)[/{theme.TEXT_DIM}]"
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
        if self.level == "error":
            icon = theme.ICON_ERROR
        elif self.level == "warning":
            icon = theme.ICON_WARNING
        elif self.level == "debug":
            icon = "·"
        else:
            icon = theme.ICON_INFO
        yield Label(f"{icon}  ", classes=f"sys-icon sys-{self.level}")
        yield Static(self.content, classes=f"sys-text sys-{self.level}-text", markup=False)


# ─────────────────────────────────────────────────────────────────────────────
# ToolTerminalWidget
# ─────────────────────────────────────────────────────────────────────────────


class ToolTerminalWidget(Collapsible):
    """An inline, expandable terminal pane nested inside a specific tool call turn.
    
    v3: Supports status badges — call mark_success() or mark_error() after
    tool execution to visually indicate the result in the collapsed title.
    """

    def __init__(self, tool_name: str, target: str, **kwargs):
        # The title shows the tool name and target (e.g., "⚙ run_bash_command → pip install")
        self._tool_name = tool_name
        self._target = target

        title = self._build_title(theme.ICON_TOOL)

        # Create the log instance attached to this specific tool execution
        self.terminal_log = RichLog(
            highlight=True,
            markup=False,
            auto_scroll=True,
            max_lines=500,
            classes="inline-terminal",
        )
        super().__init__(self.terminal_log, title=title, collapsed=True, **kwargs)

    def _build_title(self, icon: str) -> str:
        """Build a clean, truncated title string for the collapsible header."""
        if self._target:
            clean = self._target.replace('\n', ' ')
            if len(clean) > 60:
                clean = clean[:57] + "..."
            return f" {icon}  {self._tool_name} → {clean}"
        return f" {icon}  {self._tool_name}"

    def write_line(self, text: str) -> None:
        """Pipes a line of streaming stdout directly into this widget's console log."""
        self.terminal_log.write(text)

    def mark_success(self) -> None:
        """Add a visual success indicator to the collapsed title."""
        self.title = self._build_title(theme.ICON_SUCCESS)
        self.add_class("tool-terminal-success")

    def mark_error(self) -> None:
        """Add a visual error indicator to the collapsed title."""
        self.title = self._build_title(theme.ICON_ERROR)
        self.add_class("tool-terminal-error")
