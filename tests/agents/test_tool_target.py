# Citrine
# tests/agents/test_tool_target.py
# Purpose: Unit tests for tool target label formatting, skill detection,
#          and special UI decoration.

from unittest.mock import MagicMock

from src.agents.tool_target import (
    detect_skill_name,
    render_special_tool_ui,
    resolve_target,
)


def test_resolve_target_grep():
    assert (
        resolve_target({"pattern": "fn main", "path": "src/main.rs"}, "grep")
        == "'fn main' in src/main.rs"
    )
    assert resolve_target({"pattern": "TODO"}, "grep") == "'TODO' in ."


def test_resolve_target_read_file():
    assert (
        resolve_target({"path": "src/foo.py"}, "read_file")
        == "src/foo.py (Entire File)"
    )
    assert (
        resolve_target(
            {"path": "src/foo.py", "start_line": 10, "end_line": 20}, "read_file"
        )
        == "src/foo.py (Lines 10→20)"
    )
    assert (
        resolve_target({"path": "src/foo.py", "start_line": 5}, "read_file")
        == "src/foo.py (Lines 5→?)"
    )
    assert (
        resolve_target({"path": "src/foo.py", "end_line": 15}, "read_file")
        == "src/foo.py (Lines ?→15)"
    )


def test_resolve_target_sessions():
    assert resolve_target({"limit": 20}, "list_past_sessions") == "limit 20"
    assert resolve_target({}, "list_past_sessions") == "limit 10"
    assert (
        resolve_target({"session_id": "abc-123"}, "read_past_session")
        == "session abc-123"
    )
    assert resolve_target({"offset": 3}, "read_past_session") == "offset 3"
    assert (
        resolve_target({"query": "architecture"}, "search_past_sessions")
        == "'architecture'"
    )


def test_resolve_target_user_profile():
    assert (
        resolve_target({"action": "add", "fact": "prefers dark theme"}, "manage_user_profile")
        == "add 'prefers dark theme'"
    )
    long_fact = "x" * 80
    assert (
        resolve_target({"action": "add", "fact": long_fact}, "manage_user_profile")
        == f"add '{'x' * 60}...'"
    )
    assert (
        resolve_target(
            {"action": "replace", "old_text": "old", "new_fact": "new"},
            "manage_user_profile",
        )
        == "replace 'old' → 'new'"
    )
    assert (
        resolve_target({"action": "remove", "old_text": "old"}, "manage_user_profile")
        == "remove 'old'"
    )


def test_resolve_target_python_snippet():
    assert (
        resolve_target({"code": "x = 1\ny = 2\nprint(x + y)"}, "run_python_snippet")
        == "x = 1"
    )
    long_code = "a" * 80 + "\nprint(1)"
    assert resolve_target({"code": long_code}, "run_python_snippet") == f"{'a' * 60}..."


def test_resolve_target_fallback_and_action():
    assert resolve_target({"command": "cargo test"}, "bash") == "cargo test"
    assert (
        resolve_target({"action": "check", "command": "git status"})
        == "check git status"
    )


def test_resolve_target_invalid_args():
    assert resolve_target("not a dict") == ""
    assert resolve_target({}) == ""


def test_detect_skill_name():
    assert detect_skill_name("load_skill", "humanizer") == "humanizer"
    assert (
        detect_skill_name("read_file", "skills/version-control/SKILL.md")
        == "version-control"
    )
    assert detect_skill_name("read_file", "path/to/other.py") is None
    assert detect_skill_name("write_file", "skills/code/SKILL.md") is None


def test_render_special_tool_ui():
    ui = MagicMock()
    # On success with skill load
    render_special_tool_ui(ui, "load_skill", "code-intelligence", "success", "turn_123")
    ui.set_turn.assert_called_once_with("turn_123", "Code Intelligence")

    # On error, set_turn should not be called
    ui.reset_mock()
    render_special_tool_ui(ui, "load_skill", "code-intelligence", "error", "turn_123")
    ui.set_turn.assert_not_called()
