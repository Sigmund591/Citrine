# Citrine v0.2.0
# src/ui/command_provider.py
# Purpose: Bridge the app's slash-command registry into Textual's native
#          Command Palette (ctrl+p), so command discovery has one source
#          instead of two disconnected ones (palette vs. /help).
#
# Owns:
#   - SlashCommandProvider: presents `app.slash_commands` as palette Hits.
#
# Does NOT own:
#   - Command validation/execution (main.py._handle_slash_command owns that;
#     this provider only ever calls into it, never duplicates its logic).

from functools import partial
from typing import Any, cast

from textual.command import DiscoveryHit, Hit, Hits, Provider


class SlashCommandProvider(Provider):
    """Surfaces every registered `/command` inside the Command Palette."""

    async def discover(self) -> Hits:
        """Commands shown before the user types anything."""
        app = cast(Any, self.app)
        for cmd, (desc, _handler) in app.slash_commands.items():
            yield DiscoveryHit(
                cmd,
                partial(app._handle_slash_command, cmd),
                help=desc,
            )

    async def search(self, query: str) -> Hits:
        app = cast(Any, self.app)
        matcher = self.matcher(query)
        for cmd, (desc, _handler) in app.slash_commands.items():
            score = matcher.match(cmd)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(cmd),
                    partial(app._handle_slash_command, cmd),
                    help=desc,
                )
