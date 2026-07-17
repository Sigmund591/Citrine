# Citrine v0.2.0
# src/ui/widgets/agent_panel.py
# Version: 4
# Purpose: Sidebar showing live agent state with improved visual hierarchy,
#          tool budget progress bar, and cleaner recent tools display.
#          v4: Converted from polling I/O actor to pure renderer.
#          I/O (filesystem reads) moved to MemoryStatusMixin in the app shell.
#
# Owns:
#   - AgentStatePanel widget: layout, reactive properties, and watch methods
#     for turn count, skill label, memory stats, recent tools, tool budget.
#   - Visual rendering of all sidebar sections (Agent, Context, Tools).
#
# Does NOT own:
#   - Filesystem I/O for memory stats (MemoryStatusMixin pushes data here).
#   - Agent logic or session state.
#   - Theme tokens (imports from theme.py).

from textual.app import ComposeResult
from textual.containers import Vertical, Grid, Horizontal
from textual.reactive import reactive
from textual.widgets import Label, ProgressBar, Rule
from rich.markup import escape
from src.ui import theme


class AgentStatePanel(Vertical):
    """Sidebar showing live agent state: session, turn, skill, memory, recent tools."""

    turn_count = reactive(1)
    skill = reactive("—")
    index_lines = reactive(0)
    user_lines = reactive(0)
    turn_files = reactive(0)
    recent_tools = reactive(())
    tool_budget = reactive(15)
    tools_used = reactive(0)
    turn_tool_count = reactive(0)
    turn_tool_errors = reactive(0)
    dream_lock = reactive(False)
    def compose(self) -> ComposeResult:
        # ── AGENT ────────────────────────────────────────
        with Vertical(classes="sidebar-section"):
            yield Label(
                f"[{theme.PRIMARY}]◆[/{theme.PRIMARY}] [{theme.TEXT_DIM}]AGENT[/{theme.TEXT_DIM}]",
                classes="section-header",
            )
            with Grid(classes="sidebar-grid"):
                yield Label("Turn", classes="sidebar-label")
                yield Label("01", id="panel-turn", classes="sidebar-value")
                yield Label("Skill", classes="sidebar-label")
                yield Label("—", id="panel-skill", classes="sidebar-value-cyan")

        # ── CONTEXT ──────────────────────────────────────
        with Vertical(classes="sidebar-section"):
            yield Label(
                f"[{theme.ACCENT}]◇[/{theme.ACCENT}] [{theme.TEXT_DIM}]CONTEXT[/{theme.TEXT_DIM}]",
                classes="section-header",
            )
            with Grid(classes="memory-grid"):
                yield Label(
                    f"[{theme.TEXT_DIM}]{theme.ICON_MEMORY}[/{theme.TEXT_DIM}]",
                    id="panel-idx-icon",
                    classes="sidebar-icon",
                )
                yield Label("Memory", classes="sidebar-label")
                yield Label("—", id="panel-idx", classes="sidebar-value")

                yield Label(
                    f"[{theme.TEXT_DIM}]{theme.ICON_USER}[/{theme.TEXT_DIM}]",
                    id="panel-usr-icon",
                    classes="sidebar-icon",
                )
                yield Label("User", classes="sidebar-label")
                yield Label("—", id="panel-usr", classes="sidebar-value")

            yield Label("", id="panel-dreamlock", classes="sidebar-row")

        # ── TOOLS ────────────────────────────────────────
        with Vertical(classes="sidebar-section tools-section"):
            yield Label(
                f"[{theme.WARNING}]{theme.ICON_TOOL}[/{theme.WARNING}] [{theme.TEXT_DIM}]TOOLS[/{theme.TEXT_DIM}]",
                classes="section-header",
            )

            # Tool budget progress bar
            self._budget_bar = ProgressBar(
                total=self.tool_budget, show_eta=False, show_percentage=False
            )
            yield self._budget_bar
            yield Label("", id="panel-tool-budget-label", classes="sidebar-row")
            yield Label("", id="panel-tool-count", classes="sidebar-row")
            yield Label(
                f"[{theme.TEXT_DIM}]  (none yet)[/{theme.TEXT_DIM}]",
                id="panel-recent-tools",
                classes="sidebar-value",
            )

    def on_mount(self) -> None:
        self._last_index_mtime = 0.0
        self._last_user_mtime = 0.0
        self._last_turns_mtime = 0.0

    def update_memory_status(self, index_lines: int, user_lines: int, dream_lock: bool) -> None:
        """Push updated memory stats into the panel's reactive properties.

        Called by MemoryStatusMixin (in the app shell) on a 3-second interval.
        The widget itself never performs filesystem I/O — it is a pure renderer.
        """
        self.index_lines = index_lines
        self.user_lines = user_lines
        self.dream_lock = dream_lock

    def watch_turn_count(self, turn: int) -> None:
        self.query_one("#panel-turn", Label).update(f"{turn:02d}")

    def watch_skill(self, skill: str) -> None:
        display = escape(skill.replace(".md", "").replace("_", " ").title())
        self.query_one("#panel-skill", Label).update(display)

    def watch_index_lines(self, lines: int) -> None:
        if lines > 0:
            icon = f"[{theme.SUCCESS}]{theme.ICON_SUCCESS}[/{theme.SUCCESS}]"
            text = f"[{theme.TEXT}]{lines}L[/{theme.TEXT}]"
        else:
            icon = f"[{theme.TEXT_DIM}]○[/{theme.TEXT_DIM}]"
            text = f"[{theme.TEXT_DIM}]empty[/{theme.TEXT_DIM}]"
        self.query_one("#panel-idx-icon", Label).update(icon)
        self.query_one("#panel-idx", Label).update(text)

    def watch_user_lines(self, lines: int) -> None:
        if lines > 0:
            icon = f"[{theme.SUCCESS}]{theme.ICON_SUCCESS}[/{theme.SUCCESS}]"
            text = f"[{theme.TEXT}]{lines}L[/{theme.TEXT}]"
        else:
            icon = f"[{theme.TEXT_DIM}]○[/{theme.TEXT_DIM}]"
            text = f"[{theme.TEXT_DIM}]empty[/{theme.TEXT_DIM}]"
        self.query_one("#panel-usr-icon", Label).update(icon)
        self.query_one("#panel-usr", Label).update(text)

    def watch_dream_lock(self, locked: bool) -> None:
        text = f"  [{theme.THINKING}]🔒 Dream lock held[/{theme.THINKING}]" if locked else ""
        self.query_one("#panel-dreamlock", Label).update(text)

    def watch_tools_used(self, used: int) -> None:
        self._update_budget_bar()

    def watch_tool_budget(self, budget: int) -> None:
        self._update_budget_bar()

    def _update_budget_bar(self) -> None:
        """Update the tool budget progress bar and label."""
        try:
            bar = self._budget_bar
            bar.total = max(self.tool_budget, 1)
            bar.progress = min(self.tools_used, self.tool_budget)

            # Color the bar based on usage
            ratio = self.tools_used / max(self.tool_budget, 1)
            bar.remove_class("budget-healthy", "budget-warning", "budget-critical")
            if ratio < 0.6:
                bar.add_class("budget-healthy")
            elif ratio < 0.85:
                bar.add_class("budget-warning")
            else:
                bar.add_class("budget-critical")

            remaining = max(0, self.tool_budget - self.tools_used)
            color = theme.status_color(ratio)
            self.query_one("#panel-tool-budget-label", Label).update(
                f"  [{color}]{self.tools_used}[/{color}][{theme.TEXT_DIM}]/{self.tool_budget} budget ({remaining} left)[/{theme.TEXT_DIM}]"
            )
        except Exception:
            pass

    def watch_turn_tool_count(self, count: int) -> None:
        self._update_tool_counter()

    def watch_turn_tool_errors(self, _err: int) -> None:
        self._update_tool_counter()

    def _update_tool_counter(self) -> None:
        if self.turn_tool_count <= 0:
            self.query_one("#panel-tool-count", Label).update("")
            return

        err_part = (
            f", [{theme.DANGER}]{self.turn_tool_errors} err[/{theme.DANGER}]"
            if self.turn_tool_errors
            else ""
        )
        text = f"  [{theme.TEXT_DIM}]{self.turn_tool_count} calls this turn{err_part}[/{theme.TEXT_DIM}]"
        self.query_one("#panel-tool-count", Label).update(text)

    def watch_recent_tools(self, tools: tuple) -> None:
        if not tools:
            self.query_one("#panel-recent-tools", Label).update(
                f"[{theme.TEXT_DIM}]  (none yet)[/{theme.TEXT_DIM}]"
            )
            return

        lines = []
        for tool_name, status in tools:
            if status == "success":
                icon = f"[{theme.SUCCESS}]{theme.ICON_SUCCESS}[/{theme.SUCCESS}]"
            else:
                icon = f"[{theme.DANGER}]{theme.ICON_ERROR}[/{theme.DANGER}]"
            lines.append(f"  {icon} [{theme.ACCENT}]{escape(tool_name)}[/{theme.ACCENT}]")

        self.query_one("#panel-recent-tools", Label).update("\n".join(lines))
