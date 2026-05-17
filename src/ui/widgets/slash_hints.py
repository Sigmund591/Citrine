# Citrine v0.0.1
# src/ui/widgets/slash_hints.py
# Version: 1
# Purpose: Dropdown showing matching slash commands as the user types.

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.reactive import reactive
from textual.widgets import Label, Static

class SlashHints(Static):
    """
    Dropdown showing matching slash commands as the user types.
    Supports ↑/↓ to select and Tab/Enter to autocomplete.
    """

    selected = reactive(0)
    matches: tuple[tuple[str, str], ...] = ()

    BINDINGS = [
        Binding("up", "select_prev", show=False),
        Binding("down", "select_next", show=False),
    ]

    def update_matches(self, matches: list[tuple[str, str]]) -> None:
        self.matches = tuple(matches)
        self.selected = 0
        self._update_display()
        self.display = bool(matches)

    def hide(self) -> None:
        self.matches = ()
        self.display = False

    def current_command(self) -> str | None:
        if not self.matches:
            return None
        cmd, _ = self.matches[max(0, min(self.selected, len(self.matches) - 1))]
        return cmd

    def action_select_prev(self) -> None:
        if self.matches:
            self.selected = (self.selected - 1) % len(self.matches)
            self._update_display()

    def action_select_next(self) -> None:
        if self.matches:
            self.selected = (self.selected + 1) % len(self.matches)
            self._update_display()

    def _update_display(self) -> None:
        from src.ui import theme
        if not self.matches:
            self.update("")
            return
        lines = []
        for i, (cmd, desc) in enumerate(self.matches):
            if i == self.selected:
                lines.append(
                    f"[on {theme.SURFACE_HOVER}][{theme.AMBER}]{cmd:<10}[/{theme.AMBER}] "
                    f"[{theme.TEXT}]{desc}[/{theme.TEXT}][/on {theme.SURFACE_HOVER}]"
                )
            else:
                lines.append(
                    f"[{theme.CYAN}]{cmd:<10}[/{theme.CYAN}] "
                    f"[{theme.DIM}]{desc}[/{theme.DIM}]"
                )
        self.update("\n".join(lines))
