# Citrine v0.2.0
# src/ui/widgets/slash_hints.py
# Version: 2
# Purpose: Dropdown showing matching slash commands as the user types.
#          Improved visual styling with consistent theme tokens.
#
# Owns:
#   - SlashHints widget: fuzzy-match dropdown for slash commands.
#   - Command filtering and highlight rendering.
#
# Does NOT own:
#   - Slash command definitions or dispatch (main.py / agent_loop.py).
#   - Prompt bar layout.

from textual.binding import Binding
from textual.reactive import reactive
from textual.widgets import Static
from src.ui import theme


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
        if not self.matches:
            self.update("")
            return
        lines = []
        for i, (cmd, desc) in enumerate(self.matches):
            if i == self.selected:
                lines.append(
                    f"[on {theme.ELEVATED}][{theme.PRIMARY}] {theme.ICON_TURN} {cmd:<10}[/{theme.PRIMARY}] "
                    f"[{theme.TEXT}]{desc}[/{theme.TEXT}][/on {theme.ELEVATED}]"
                )
            else:
                lines.append(
                    f"[{theme.ACCENT}]   {cmd:<10}[/{theme.ACCENT}] "
                    f"[{theme.TEXT_DIM}]{desc}[/{theme.TEXT_DIM}]"
                )
        self.update("\n".join(lines))
