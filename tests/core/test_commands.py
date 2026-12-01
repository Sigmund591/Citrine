# Citrine
# tests/core/test_commands.py
# Purpose: Unit tests for core slash-command registry, resolution, scoping, and help formatting.

from unittest.mock import MagicMock

import pytest

from src.core.commands import (
    COMMAND_REGISTRY,
    CommandAction,
    CommandDef,
    CommandScope,
    ResolvedCommand,
    get_command_matches,
    get_help_text,
    resolve_command,
)


def test_command_registry_integrity():
    """Verify registry invariants: uniqueness of names, uniqueness of aliases, valid actions/scopes."""
    names = set()
    all_aliases = set()

    for cmd in COMMAND_REGISTRY:
        assert isinstance(cmd.name, str) and cmd.name
        assert cmd.name not in names, f"Duplicate command name: {cmd.name}"
        names.add(cmd.name)

        assert isinstance(cmd.action, CommandAction)
        assert isinstance(cmd.scope, CommandScope)

        for alias in cmd.aliases:
            assert isinstance(alias, str) and alias
            assert alias not in all_aliases, f"Duplicate alias: {alias}"
            assert alias not in names, f"Alias {alias} conflicts with command name"
            all_aliases.add(alias)


def test_command_def_applies_to():
    """Verify scope filtering on CommandDef."""
    all_cmd = CommandDef("test_all", "desc", scope=CommandScope.ALL)
    assert all_cmd.applies_to(CommandScope.ALL) is True
    assert all_cmd.applies_to(CommandScope.TUI) is True
    assert all_cmd.applies_to(CommandScope.WEB) is True

    tui_cmd = CommandDef("test_tui", "desc", scope=CommandScope.TUI)
    assert tui_cmd.applies_to(CommandScope.ALL) is True
    assert tui_cmd.applies_to(CommandScope.TUI) is True
    assert tui_cmd.applies_to(CommandScope.WEB) is False

    web_cmd = CommandDef("test_web", "desc", scope=CommandScope.WEB)
    assert web_cmd.applies_to(CommandScope.ALL) is True
    assert web_cmd.applies_to(CommandScope.TUI) is False
    assert web_cmd.applies_to(CommandScope.WEB) is True


def test_command_def_format_help_line():
    """Verify single-line formatting with aliases and arg specifications."""
    cmd = CommandDef(
        name="undo",
        description="Rollback turn",
        aliases=("u",),
        arg_spec="[turn]",
    )
    assert cmd.format_help_line() == "/undo (or /u) [turn] - Rollback turn"

    simple_cmd = CommandDef("chat", "Chat mode")
    assert simple_cmd.format_help_line() == "/chat - Chat mode"


def test_resolve_command_basic():
    """Test primary command resolution."""
    res = resolve_command("/clear")
    assert res is not None
    assert isinstance(res, ResolvedCommand)
    assert res.definition.name == "clear"
    assert res.action == CommandAction.CLEAR
    assert res.command_token == "clear"
    assert res.args == ""
    assert res.action_arg is None


def test_resolve_command_aliases():
    """Test alias resolution for various commands."""
    res_c = resolve_command("/c")
    assert res_c is not None
    assert res_c.definition.name == "clear"
    assert res_c.command_token == "c"
    assert res_c.action == CommandAction.CLEAR

    res_cls = resolve_command("/cls")
    assert res_cls is not None
    assert res_cls.definition.name == "clear"
    assert res_cls.command_token == "cls"

    res_u = resolve_command("/u")
    assert res_u is not None
    assert res_u.definition.name == "undo"
    assert res_u.action == CommandAction.UNDO

    res_q = resolve_command("/q")
    assert res_q is not None
    assert res_q.definition.name == "exit"
    assert res_q.action == CommandAction.EXIT

    res_h = resolve_command("/h")
    assert res_h is not None
    assert res_h.definition.name == "help"

    res_qm = resolve_command("/?")
    assert res_qm is not None
    assert res_qm.definition.name == "help"


def test_resolve_command_case_and_whitespace():
    """Test case insensitivity and whitespace resilience."""
    res = resolve_command("  /CLEAR   ")
    assert res is not None
    assert res.definition.name == "clear"

    res_undo = resolve_command("  /UNDO   2   ")
    assert res_undo is not None
    assert res_undo.definition.name == "undo"
    assert res_undo.args == "2"


def test_resolve_command_arguments():
    """Test argument extraction."""
    res = resolve_command("/undo 5")
    assert res is not None
    assert res.command_token == "undo"
    assert res.args == "5"

    res_skill = resolve_command("/skill my_skill")
    assert res_skill is not None
    assert res_skill.command_token == "skill"
    assert res_skill.args == "my_skill"


def test_resolve_command_mode_switch():
    """Test mode switch action and action_arg resolution."""
    res_agent = resolve_command("/agent")
    assert res_agent is not None
    assert res_agent.action == CommandAction.MODE_SWITCH
    assert res_agent.action_arg == "agent"

    res_a = resolve_command("/a")
    assert res_a is not None
    assert res_a.action == CommandAction.MODE_SWITCH
    assert res_a.action_arg == "agent"

    res_plan = resolve_command("/plan")
    assert res_plan is not None
    assert res_plan.action == CommandAction.MODE_SWITCH
    assert res_plan.action_arg == "plan"

    res_chat = resolve_command("/chat")
    assert res_chat is not None
    assert res_chat.action == CommandAction.MODE_SWITCH
    assert res_chat.action_arg == "chat"


def test_resolve_command_non_commands():
    """Test non-slash strings, empty slash, and unknown commands."""
    assert resolve_command("hello world") is None
    assert resolve_command("clear") is None
    assert resolve_command("") is None
    assert resolve_command("   ") is None
    assert resolve_command("/") is None
    assert resolve_command("/   ") is None
    assert resolve_command("/unknown_command_xyz") is None


def test_resolve_command_scoping():
    """Test scope filtering in command resolution."""
    # /exit is TUI only
    assert resolve_command("/exit", scope=CommandScope.TUI) is not None
    assert resolve_command("/exit", scope=CommandScope.ALL) is not None
    assert resolve_command("/exit", scope=CommandScope.WEB) is None

    # /copy is TUI only
    assert resolve_command("/copy", scope=CommandScope.TUI) is not None
    assert resolve_command("/copy", scope=CommandScope.WEB) is None

    # /home is TUI only
    assert resolve_command("/home", scope=CommandScope.TUI) is not None
    assert resolve_command("/home", scope=CommandScope.WEB) is None

    # /skill is TUI only
    assert resolve_command("/skill", scope=CommandScope.TUI) is not None
    assert resolve_command("/skill", scope=CommandScope.WEB) is None

    # /clear is ALL
    assert resolve_command("/clear", scope=CommandScope.TUI) is not None
    assert resolve_command("/clear", scope=CommandScope.WEB) is not None

    # /agent is ALL
    assert resolve_command("/agent", scope=CommandScope.TUI) is not None
    assert resolve_command("/agent", scope=CommandScope.WEB) is not None


def test_get_help_text():
    """Test canonical help text generation with scope filtering."""
    all_help = get_help_text(scope=CommandScope.ALL)
    assert "Available Slash Commands:" in all_help
    assert "/help" in all_help
    assert "/exit" in all_help
    assert "/copy" in all_help
    assert "/clear" in all_help

    web_help = get_help_text(scope=CommandScope.WEB)
    assert "Available Slash Commands:" in web_help
    assert "/clear" in web_help
    assert "/agent" in web_help
    assert "/undo (or /u) [turn]" in web_help
    # TUI-only commands must NOT appear in web help
    assert "/exit" not in web_help
    assert "/copy" not in web_help
    assert "/home" not in web_help
    assert "/skill" not in web_help


def test_get_command_matches():
    """Test autocomplete prefix matching and scoping."""
    matches = get_command_matches("/he", scope=CommandScope.ALL)
    cmds = [m[0] for m in matches]
    assert "/help" in cmds

    # Match without slash
    matches_no_slash = get_command_matches("he", scope=CommandScope.ALL)
    cmds_no_slash = [m[0] for m in matches_no_slash]
    assert "/help" in cmds_no_slash

    # Web scope should not match /exit
    web_matches = get_command_matches("/ex", scope=CommandScope.WEB)
    assert len(web_matches) == 0

    tui_matches = get_command_matches("/ex", scope=CommandScope.TUI)
    assert any(m[0] == "/exit" for m in tui_matches)


@pytest.mark.asyncio
async def test_websession_handle_command_full_dispatch():
    """Test WebSession.handle_command using canonical action dispatch."""
    from src.web.session import WebSession

    sess = WebSession("test_cmd_dispatch")
    sess.bridge = MagicMock()
    sess.scribe = MagicMock()

    # /help
    assert await sess.handle_command("/help") is True
    sess.bridge.info.assert_called()
    help_arg = sess.bridge.info.call_args[0][0]
    assert "Available Slash Commands:" in help_arg
    assert "/exit" not in help_arg

    # /agent
    assert await sess.handle_command("/agent") is True
    assert sess._active_mode == "agent"

    # /plan
    assert await sess.handle_command("/p") is True
    assert sess._active_mode == "plan"

    # /chat
    assert await sess.handle_command("/chat") is True
    assert sess._active_mode == "chat"

    # /sidebar
    assert await sess.handle_command("/sb") is True
    sess.bridge.toggle_sidebar.assert_called_once()

    # /clear resets active mode to agent
    sess._active_mode = "plan"
    assert await sess.handle_command("/clear") is True
    assert sess._active_mode == "agent"

    # TUI-only command rejected on web
    assert await sess.handle_command("/exit") is False
    assert await sess.handle_command("/copy") is False
    assert await sess.handle_command("/unknown") is False
    assert await sess.handle_command("just a prompt") is False


def test_resolve_mode():
    from src.core.commands import MODE_DESCRIPTIONS, SUPPORTED_MODES, resolve_mode

    for mode in SUPPORTED_MODES:
        assert mode in MODE_DESCRIPTIONS
        res = resolve_mode(mode)
        assert res is not None
        assert res[0] == mode
        assert res[1] == MODE_DESCRIPTIONS[mode]

    # Case-insensitive and whitespace-tolerant
    assert resolve_mode("  PLAN  ") == ("plan", MODE_DESCRIPTIONS["plan"])
    assert resolve_mode("Chat") == ("chat", MODE_DESCRIPTIONS["chat"])

    # Unsupported modes
    assert resolve_mode("unknown") is None
    assert resolve_mode("") is None
