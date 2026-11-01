# Citrine
# tests/tui/test_command_controller.py
# Purpose: Unit tests for CommandController slash-command handlers.

from unittest.mock import MagicMock

from src.tui.controllers.command_controller import CommandController


def test_command_controller_mode_switches():
    app = MagicMock()
    app._active_mode = "agent"
    cmd = CommandController(app)

    assert cmd.dispatch("/plan") is True
    assert app._active_mode == "plan"
    app.info.assert_called_with("Mode: Planning — produce a structured plan before acting.")

    assert cmd.dispatch("/chat") is True
    assert app._active_mode == "chat"
    app.info.assert_called_with("Mode: Conversational — direct response, no tools.")

    assert cmd.dispatch("/agent") is True
    assert app._active_mode == "agent"
    app.info.assert_called_with("Mode: Agent — full agentic execution with tools.")


def test_command_controller_ui_stubs():
    app = MagicMock()
    cmd = CommandController(app)

    cmd._cmd_clear("")
    app.action_clear_chat.assert_called_once()

    cmd._cmd_home("")
    app.action_home.assert_called_once()

    cmd._cmd_copy("")
    app.action_copy_last.assert_called_once()

    cmd._cmd_sidebar("")
    app.action_toggle_sidebar.assert_called_once()


def test_command_controller_help():
    app = MagicMock()
    cmd = CommandController(app)

    cmd._cmd_help("")
    app.print_static_message.assert_called_once()


def test_command_controller_skill_empty():
    app = MagicMock()
    cmd = CommandController(app)

    cmd._cmd_skill("   ")
    app.warn.assert_called_with("Usage: /skill <name>  (e.g. /skill agent)")


def test_command_controller_consolidate():
    app = MagicMock()
    app.scribe = MagicMock()
    cmd = CommandController(app)

    cmd._cmd_consolidate("")
    app.scribe.rebuild_index.assert_called_once()
    app.info.assert_called_with("Memory index (MEMORY.md) consolidated.")


def test_command_controller_undo_no_session():
    app = MagicMock()
    app.session_id = None
    cmd = CommandController(app)

    cmd._cmd_undo("")
    app.warn.assert_called_with("No active session to undo.")


def test_command_controller_exit():
    app = MagicMock()
    app._agent_busy = False
    cmd = CommandController(app)

    cmd._cmd_exit("")
    app.exit.assert_called_once()


def test_command_controller_dispatch():
    app = MagicMock()
    cmd = CommandController(app)

    # Not a slash command
    assert cmd.dispatch("hello world") is False

    # Unknown command
    assert cmd.dispatch("/unknown_xyz") is True
    app.warn.assert_called_once()

    # Known command
    assert cmd.dispatch("/clear") is True
    app.action_clear_chat.assert_called_once()


def test_command_controller_get_matches():
    app = MagicMock()
    cmd = CommandController(app)

    matches = cmd.get_matches("/he")
    commands = [c for c, _ in matches]
    assert "/help" in commands


def test_command_controller_undo_syncs_turn_count(tmp_path):
    from unittest.mock import patch
    app = MagicMock()
    app.session_id = "test_undo_session"
    app.turn_count = 3
    app.session_log.events = []
    app.workspace_context.workspace_root = tmp_path
    app.scribe = None

    cmd = CommandController(app)

    with patch(
        "src.tui.controllers.command_controller.rollback_turn_state",
        return_value={"success": True, "target_turn": 2, "turns": [], "reverted_files": ["file1.py"]},
    ):
        cmd._cmd_undo("2")

    assert app.turn_count == 1
    app._sync_turn_count.assert_called_once()
    app.info.assert_called_with("Rolled back turn 2 (1 files reverted).")
