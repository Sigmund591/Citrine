# Citrine
# tests/tui/test_submit_session_title.py
# Purpose: Verify TUI prompt submission records session titles through the
#          canonical `set_session_title` SSOT (first prompt wins, sanitized).

from unittest.mock import MagicMock

import pytest

from src.memory.session_store import _SESSION_TITLE_CACHE, clear_session_title_cache
from src.tui.app import CitrineOS


@pytest.fixture(autouse=True)
def _isolated_title_cache():
    clear_session_title_cache()
    yield
    clear_session_title_cache()


def _make_host(session_id: str) -> MagicMock:
    """Stub `self` for CitrineOS.on_history_input_submitted.

    `commands.dispatch` returns True so the handler stops right after the
    title/sidebar block, before any agent work is scheduled.
    """
    host = MagicMock()
    host.session_id = session_id
    host._session_panel._title_cache = _SESSION_TITLE_CACHE
    host.commands.dispatch.return_value = True
    return host


async def _submit(host: MagicMock, text: str) -> None:
    message = MagicMock()
    message.value = text
    await CitrineOS.on_history_input_submitted(host, message)


@pytest.mark.asyncio
async def test_first_prompt_title_is_not_overwritten_by_later_prompts():
    host = _make_host("20261015_184500")

    await _submit(host, "Refactor the session store")
    await _submit(host, "Now also fix the tests")

    assert _SESSION_TITLE_CACHE["20261015_184500"] == "Refactor the session store"


@pytest.mark.asyncio
async def test_prompt_title_is_sanitized_by_format_session_title():
    host = _make_host("20261015_184501")

    await _submit(host, "Explain   the\n\nagent   loop")

    assert _SESSION_TITLE_CACHE["20261015_184501"] == "Explain the agent loop"


@pytest.mark.asyncio
async def test_placeholder_prompt_does_not_become_title():
    host = _make_host("20261015_184502")

    await _submit(host, "chat")

    assert "20261015_184502" not in _SESSION_TITLE_CACHE


@pytest.mark.asyncio
async def test_slash_command_does_not_set_title():
    host = _make_host("20261015_184503")

    await _submit(host, "/help")

    assert "20261015_184503" not in _SESSION_TITLE_CACHE
