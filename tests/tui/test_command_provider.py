# Citrine v0.5.0
# tests/tui/test_command_provider.py
# Purpose: Unit tests for SlashCommandProvider command palette integration.

from unittest.mock import MagicMock

import pytest

from src.tui.command_provider import SlashCommandProvider


@pytest.mark.asyncio
async def test_slash_command_provider_discover():
    screen = MagicMock()
    app = MagicMock()
    screen.app = app
    app.commands = MagicMock()
    app.commands.commands = {
        "/help": ("Show help", MagicMock()),
        "/clear": ("Clear chat", MagicMock()),
    }

    provider = SlashCommandProvider(screen)

    hits = [hit async for hit in provider.discover()]
    assert len(hits) == 2
    commands = [h.text for h in hits]
    assert "/help" in commands
    assert "/clear" in commands

    # Trigger command execution
    help_hit = next(h for h in hits if h.text == "/help")
    help_hit.command()
    app.commands.dispatch.assert_called_once_with("/help")


@pytest.mark.asyncio
async def test_slash_command_provider_search():
    screen = MagicMock()
    app = MagicMock()
    screen.app = app
    app.commands = MagicMock()
    app.commands.commands = {
        "/help": ("Show help", MagicMock()),
        "/clear": ("Clear chat", MagicMock()),
    }

    provider = SlashCommandProvider(screen)

    hits = [hit async for hit in provider.search("cl")]
    assert len(hits) >= 1
    assert any("clear" in str(h.text) for h in hits)
