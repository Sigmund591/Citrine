# Citrine v0.5.0
# src/core/commands.py
# Purpose: Single slash-command vocabulary shared by every interface. Parsing turns
#          user input into abstract intents; each adapter (Textual TUI, web
#          session) decides how to execute an intent against its own surface.
# Does NOT own: any widget, WebSocket, or session mutation logic.
from dataclasses import dataclass
from typing import Callable, Literal


@dataclass
class CommandDef:
    name: str
    description: str
    aliases: tuple[str, ...]
    handler_method: str  # The string name of the method on CitrineOS to call


COMMAND_REGISTRY = [
    CommandDef("help", "Show available slash commands", ("h", "?"), "_cmd_help"),
    CommandDef("clear", "Clear timeline & turn counter", ("c", "cls"), "_cmd_clear"),
    CommandDef("copy", "Copy last agent response to clipboard", ("cp",), "_cmd_copy"),
    CommandDef("sidebar", "Toggle sidebar visibility", ("sb",), "_cmd_sidebar"),
    CommandDef(
        "skill", "Switch active skill (e.g. /skill agent)", ("s",), "_cmd_skill"
    ),
    CommandDef("exit", "Quit the application", ("q", "quit"), "_cmd_exit"),
    CommandDef("home", "Return to the main menu (Dashboard)", ("hm",), "_cmd_home"),
    CommandDef("agent", "Switch to full agentic mode with tools (default)", ("a",), "_cmd_agent"),
    CommandDef("plan", "Switch to planning mode — produce a structured plan before acting", ("p",), "_cmd_plan"),
    CommandDef("chat", "Switch to conversational mode — direct response, no tools", (), "_cmd_chat"),
    CommandDef("consolidate", "Rebuild MEMORY.md index from memory folders", ("cons",), "_cmd_consolidate"),
    CommandDef("undo", "Rollback the most recent turn and restore workspace", ("u",), "_cmd_undo"),
]


# ── Intents ─────────────────────────────────────────────────────────────────
# Interface-neutral descriptions of "what the user asked for".

@dataclass(frozen=True)
class ShowHelpIntent:
    pass


@dataclass(frozen=True)
class ClearHistoryIntent:
    pass


@dataclass(frozen=True)
class CopyLastResponseIntent:
    pass


@dataclass(frozen=True)
class ToggleSidebarIntent:
    pass


@dataclass(frozen=True)
class SwitchSkillIntent:
    skill: str = ""


@dataclass(frozen=True)
class ExitIntent:
    pass


@dataclass(frozen=True)
class GoHomeIntent:
    pass


@dataclass(frozen=True)
class SetModeIntent:
    mode: Literal["agent", "plan", "chat"]


@dataclass(frozen=True)
class ConsolidateMemoryIntent:
    pass


@dataclass(frozen=True)
class UndoTurnIntent:
    turn: int | None = None  # None = most recent turn


CommandIntent = (
    ShowHelpIntent
    | ClearHistoryIntent
    | CopyLastResponseIntent
    | ToggleSidebarIntent
    | SwitchSkillIntent
    | ExitIntent
    | GoHomeIntent
    | SetModeIntent
    | ConsolidateMemoryIntent
    | UndoTurnIntent
)

_INTENT_BUILDERS: dict[str, Callable[[str], CommandIntent]] = {
    "help": lambda _arg: ShowHelpIntent(),
    "clear": lambda _arg: ClearHistoryIntent(),
    "copy": lambda _arg: CopyLastResponseIntent(),
    "sidebar": lambda _arg: ToggleSidebarIntent(),
    "skill": lambda arg: SwitchSkillIntent(arg.strip()),
    "exit": lambda _arg: ExitIntent(),
    "home": lambda _arg: GoHomeIntent(),
    "agent": lambda _arg: SetModeIntent("agent"),
    "plan": lambda _arg: SetModeIntent("plan"),
    "chat": lambda _arg: SetModeIntent("chat"),
    "consolidate": lambda _arg: ConsolidateMemoryIntent(),
    "undo": lambda arg: UndoTurnIntent(int(arg) if arg.strip().isdigit() else None),
}

_LOOKUP: dict[str, CommandDef] = {}
for _cmd in COMMAND_REGISTRY:
    _LOOKUP[_cmd.name] = _cmd
    for _alias in _cmd.aliases:
        _LOOKUP[_alias] = _cmd


def find_command(token: str) -> CommandDef | None:
    """Resolve a name or alias (with or without the leading slash)."""
    return _LOOKUP.get(token.lstrip("/").lower())


def parse_command(raw: str) -> CommandIntent | None:
    """Turn `/name [arg]` into an intent, or None if it is not a known command."""
    parts = raw.strip().split(maxsplit=1)
    if not parts or not parts[0].startswith("/"):
        return None
    cmd = find_command(parts[0])
    if cmd is None:
        return None
    return _INTENT_BUILDERS[cmd.name](parts[1] if len(parts) > 1 else "")


def format_help(names: set[str] | None = None) -> str:
    """Plain-text command reference; `names` limits it to commands an interface supports."""
    lines = ["Available Slash Commands:"]
    for cmd in COMMAND_REGISTRY:
        if names is not None and cmd.name not in names:
            continue
        aliases = ", ".join(f"/{a}" for a in cmd.aliases)
        label = f"/{cmd.name}" + (f" (or {aliases})" if aliases else "")
        lines.append(f"  {label} - {cmd.description}")
    return "\n".join(lines)
