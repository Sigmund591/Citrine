

# ── Interface-neutral intents ───────────────────────────────────────────────

def test_parse_command_resolves_names_and_aliases():
    from src.core.commands import (
        ClearHistoryIntent,
        SetModeIntent,
        UndoTurnIntent,
        parse_command,
    )

    assert parse_command("/clear") == ClearHistoryIntent()
    assert parse_command("/CLS") == ClearHistoryIntent()
    assert parse_command("/p") == SetModeIntent("plan")
    assert parse_command("/undo") == UndoTurnIntent(None)
    assert parse_command("/u 3") == UndoTurnIntent(3)
    assert parse_command("/undo nope") == UndoTurnIntent(None)


def test_parse_command_rejects_non_commands():
    from src.core.commands import parse_command

    assert parse_command("hello") is None
    assert parse_command("") is None
    assert parse_command("/nonexistent") is None


def test_every_registered_command_has_an_intent():
    from src.core.commands import COMMAND_REGISTRY, parse_command

    for cmd in COMMAND_REGISTRY:
        assert parse_command(f"/{cmd.name}") is not None
        for alias in cmd.aliases:
            assert parse_command(f"/{alias}") == parse_command(f"/{cmd.name}")


def test_format_help_filters_to_supported_commands():
    from src.core.commands import format_help

    text = format_help({"clear", "undo"})
    assert "/clear (or /c, /cls)" in text
    assert "/undo" in text
    assert "/copy" not in text
