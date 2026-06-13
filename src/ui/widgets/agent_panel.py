# Citrine v0.0.9
# src/ui/widgets/agent_panel.py
# Version: 1
# Purpose: Sidebar showing live agent state using a modern Grid layout and ProgressBar.

from textual.app import ComposeResult
from textual.containers import Vertical, Grid
from textual.reactive import reactive
from textual.widgets import Label
from rich.markup import escape
from pathlib import Path
from textual import work
from src.ui.theme import (
    ACCENT as _CYAN,
    SUCCESS as _GREEN,
    DANGER as _RED,
    THINKING as _VIOLET,
    TEXT_DIM as _DIM,
)

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]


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
        # -- AGENT STATE --
        with Vertical(classes="sidebar-section"):
            yield Label("AGENT STATE", classes="section-header")
            with Grid(classes="sidebar-grid"):
                yield Label("Turn", classes="sidebar-label")
                yield Label("01", id="panel-turn", classes="sidebar-value")
                yield Label("Skill", classes="sidebar-label")
                yield Label("—", id="panel-skill", classes="sidebar-value-cyan")

        # -- MEMORY --
        with Vertical(classes="sidebar-section"):
            yield Label("CONTEXT", classes="section-header")
            with Grid(classes="memory-grid"):
                yield Label(
                    f"[{_DIM}]○[/{_DIM}]", id="panel-idx-icon", classes="sidebar-icon"
                )
                yield Label("MEMORY", classes="sidebar-label")
                yield Label("0L", id="panel-idx", classes="sidebar-value")

                yield Label(
                    f"[{_DIM}]○[/{_DIM}]", id="panel-usr-icon", classes="sidebar-icon"
                )
                yield Label("USER", classes="sidebar-label")
                yield Label("0L", id="panel-usr", classes="sidebar-value")

                yield Label(" ", classes="sidebar-icon")
                yield Label("Turns", classes="sidebar-label")
                yield Label("0", id="panel-turns", classes="sidebar-value")

            yield Label("", id="panel-dreamlock", classes="sidebar-row")

        # -- TOOLS --
        with Vertical(classes="sidebar-section tools-section"):
            yield Label("TOOLS", classes="section-header")

            yield Label("", id="panel-tool-count", classes="sidebar-row")
            yield Label(
                f"[{_DIM}]  (none yet)[/{_DIM}]",
                id="panel-recent-tools",
                classes="sidebar-value",
            )

    def on_mount(self) -> None:
        self._last_index_mtime = 0.0
        self._last_user_mtime = 0.0
        self._last_turns_mtime = 0.0
        self.refresh_memory_status()
        self.set_interval(3.0, self.refresh_memory_status)

    @work(thread=True)
    def refresh_memory_status(self) -> None:
        memory_dir = WORKSPACE_ROOT / ".citrine" / "memory"

        def _count_lines(path):
            if not path.exists():
                return 0
            with open(path, "r", encoding="utf-8") as f:
                return sum(1 for _ in f)

        idx_path = memory_dir / "MEMORY.md"
        try:
            mtime = idx_path.stat().st_mtime
            if mtime > self._last_index_mtime:
                self.index_lines = _count_lines(idx_path)
                self._last_index_mtime = mtime
        except OSError:
            self.index_lines = 0
            self._last_index_mtime = 0.0

        usr_path = memory_dir / "USER.md"
        try:
            mtime = usr_path.stat().st_mtime
            if mtime > self._last_user_mtime:
                self.user_lines = _count_lines(usr_path)
                self._last_user_mtime = mtime
        except OSError:
            self.user_lines = 0
            self._last_user_mtime = 0.0

        sessions_dir = WORKSPACE_ROOT / ".citrine" / "sessions"
        try:
            # Get the max mtime across the sessions dir and all turns subdirs
            t_dirs = list(sessions_dir.glob("*/turns"))
            mtime = (
                max(
                    [d.stat().st_mtime for d in t_dirs] + [sessions_dir.stat().st_mtime]
                )
                if t_dirs
                else sessions_dir.stat().st_mtime
            )
            if mtime > self._last_turns_mtime:
                self.turn_files = len(
                    [
                        p
                        for p in sessions_dir.rglob("turn.md")
                        if p.parent.name.startswith("turn_")
                    ]
                )
                self._last_turns_mtime = mtime
        except OSError:
            self.turn_files = 0
            self._last_turns_mtime = 0.0

        self.dream_lock = (memory_dir / ".dream_lock").exists()

    def watch_turn_count(self, turn: int) -> None:
        self.query_one("#panel-turn", Label).update(f"{turn:02d}")

    def watch_skill(self, skill: str) -> None:
        display = escape(skill.replace(".md", "").replace("_", " ").title())
        self.query_one("#panel-skill", Label).update(display)

    def watch_index_lines(self, lines: int) -> None:
        icon = f"[{_GREEN}]✓[/{_GREEN}]" if lines > 0 else f"[{_DIM}]○[/{_DIM}]"
        self.query_one("#panel-idx-icon", Label).update(icon)
        self.query_one("#panel-idx", Label).update(f"{lines}L")

    def watch_user_lines(self, lines: int) -> None:
        icon = f"[{_GREEN}]✓[/{_GREEN}]" if lines > 0 else f"[{_DIM}]○[/{_DIM}]"
        self.query_one("#panel-usr-icon", Label).update(icon)
        self.query_one("#panel-usr", Label).update(f"{lines}L")

    def watch_turn_files(self, count: int) -> None:
        self.query_one("#panel-turns", Label).update(str(count))

    def watch_dream_lock(self, locked: bool) -> None:
        text = f"  [{_VIOLET}]🔒 Dream lock held[/{_VIOLET}]" if locked else ""
        self.query_one("#panel-dreamlock", Label).update(text)

    def watch_turn_tool_count(self, count: int) -> None:
        self._update_tool_counter()

    def watch_turn_tool_errors(self, err: int) -> None:
        self._update_tool_counter()

    def _update_tool_counter(self) -> None:
        if self.turn_tool_count <= 0:
            self.query_one("#panel-tool-count", Label).update("")
            return

        err_part = (
            f", [{_RED}]{self.turn_tool_errors} err[/{_RED}]"
            if self.turn_tool_errors
            else ""
        )
        text = f"  [{_DIM}]{self.turn_tool_count} calls{err_part}[/{_DIM}]"
        self.query_one("#panel-tool-count", Label).update(text)

    def watch_recent_tools(self, tools: tuple) -> None:
        if not tools:
            self.query_one("#panel-recent-tools", Label).update(
                f"[{_DIM}]  (none yet)[/{_DIM}]"
            )
            return

        lines = []
        for tool_name, status in tools:
            icon = (
                f"[{_GREEN}]✓[/{_GREEN}]"
                if status == "success"
                else f"[{_RED}]✗[/{_RED}]"
            )
            lines.append(f"  {icon} [{_CYAN}]{escape(tool_name)}[/{_CYAN}]")

        self.query_one("#panel-recent-tools", Label).update("\n".join(lines))
