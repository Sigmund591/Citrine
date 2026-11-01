# Citrine
# src/core/commands.py
# Purpose: Single source of truth for slash commands, aliases, scoping, and dispatch.
#          `COMMAND_REGISTRY`, `SUPPORTED_MODES`, `MODE_DESCRIPTIONS`, `resolve_mode()`, and `resolve_command()`
#          define canonical slash commands, aliases, scoping (`CommandScope`), supported execution modes,
#          mode descriptions, and action dispatch across TUI and Web.

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CommandScope(str, Enum):
    """Execution runtime target for slash commands."""

    ALL = "all"
    TUI = "tui"
    WEB = "web"


SUPPORTED_MODES: tuple[str, ...] = ("agent", "chat", "plan")

MODE_DESCRIPTIONS: dict[str, str] = {
    "agent": "Mode: Agent — full agentic execution with tools.",
    "plan": "Mode: Planning — produce a structured plan before acting.",
    "chat": "Mode: Conversational — direct response, no tools.",
}


def resolve_mode(mode_candidate: str) -> tuple[str, str] | None:
    """Validate and resolve a target execution mode candidate.

    Args:
        mode_candidate: Raw mode string (e.g. 'agent', 'Chat', ' PLAN ').

    Returns:
        Tuple of (canonical_mode, description) if valid, or None if unsupported.
    """
    clean = mode_candidate.strip().lower()
    if clean in MODE_DESCRIPTIONS:
        return clean, MODE_DESCRIPTIONS[clean]
    return None


class CommandAction(str, Enum):
    """Core domain action triggered by a slash command."""

    HELP = "help"
    CLEAR = "clear"
    COPY = "copy"
    SIDEBAR_TOGGLE = "sidebar_toggle"
    SKILL_SWITCH = "skill_switch"
    EXIT = "exit"
    HOME = "home"
    MODE_SWITCH = "mode_switch"
    CONSOLIDATE = "consolidate"
    UNDO = "undo"


@dataclass(frozen=True)
class CommandDef:
    """Definition and metadata for a slash command."""

    name: str
    description: str
    aliases: tuple[str, ...] = ()
    action: CommandAction = CommandAction.HELP
    scope: CommandScope = CommandScope.ALL
    arg_spec: str = ""
    action_arg: str | None = None
    handler_method: str = ""

    def applies_to(self, scope: CommandScope) -> bool:
        """Return True if this command is supported in the requested scope."""
        return scope == CommandScope.ALL or self.scope == CommandScope.ALL or self.scope == scope

    def format_help_line(self) -> str:
        """Format a single-line summary with aliases and arguments for /help."""
        alias_str = f" (or {', '.join('/' + a for a in self.aliases)})" if self.aliases else ""
        arg_str = f" {self.arg_spec}" if self.arg_spec else ""
        return f"/{self.name}{alias_str}{arg_str} - {self.description}"


@dataclass(frozen=True)
class ResolvedCommand:
    """Dispatched payload resulting from successfully resolving a raw slash input."""

    definition: CommandDef
    action: CommandAction
    raw_text: str
    command_token: str
    args: str
    action_arg: str | None = None


COMMAND_REGISTRY: list[CommandDef] = [
    CommandDef(
        name="help",
        description="Show available slash commands",
        aliases=("h", "?"),
        action=CommandAction.HELP,
        scope=CommandScope.ALL,
        handler_method="_cmd_help",
    ),
    CommandDef(
        name="clear",
        description="Clear timeline & turn counter",
        aliases=("c", "cls"),
        action=CommandAction.CLEAR,
        scope=CommandScope.ALL,
        handler_method="_cmd_clear",
    ),
    CommandDef(
        name="copy",
        description="Copy last agent response to clipboard",
        aliases=("cp",),
        action=CommandAction.COPY,
        scope=CommandScope.TUI,
        handler_method="_cmd_copy",
    ),
    CommandDef(
        name="sidebar",
        description="Toggle sidebar visibility",
        aliases=("sb",),
        action=CommandAction.SIDEBAR_TOGGLE,
        scope=CommandScope.ALL,
        handler_method="_cmd_sidebar",
    ),
    CommandDef(
        name="skill",
        description="Switch active skill (e.g. /skill agent)",
        aliases=("s",),
        action=CommandAction.SKILL_SWITCH,
        scope=CommandScope.TUI,
        arg_spec="<name>",
        handler_method="_cmd_skill",
    ),
    CommandDef(
        name="exit",
        description="Quit the application",
        aliases=("q", "quit"),
        action=CommandAction.EXIT,
        scope=CommandScope.TUI,
        handler_method="_cmd_exit",
    ),
    CommandDef(
        name="home",
        description="Return to the main menu (Dashboard)",
        aliases=("hm",),
        action=CommandAction.HOME,
        scope=CommandScope.TUI,
        handler_method="_cmd_home",
    ),
    CommandDef(
        name="agent",
        description="Switch to full agentic mode with tools (default)",
        aliases=("a",),
        action=CommandAction.MODE_SWITCH,
        scope=CommandScope.ALL,
        action_arg="agent",
        handler_method="_handle_mode_switch",
    ),
    CommandDef(
        name="plan",
        description="Switch to planning mode — produce a structured plan before acting",
        aliases=("p",),
        action=CommandAction.MODE_SWITCH,
        scope=CommandScope.ALL,
        action_arg="plan",
        handler_method="_handle_mode_switch",
    ),
    CommandDef(
        name="chat",
        description="Switch to conversational mode — direct response, no tools",
        aliases=(),
        action=CommandAction.MODE_SWITCH,
        scope=CommandScope.ALL,
        action_arg="chat",
        handler_method="_handle_mode_switch",
    ),
    CommandDef(
        name="consolidate",
        description="Rebuild MEMORY.md index from memory folders",
        aliases=("cons",),
        action=CommandAction.CONSOLIDATE,
        scope=CommandScope.ALL,
        handler_method="_cmd_consolidate",
    ),
    CommandDef(
        name="undo",
        description="Rollback the most recent turn and restore workspace",
        aliases=("u",),
        action=CommandAction.UNDO,
        scope=CommandScope.ALL,
        arg_spec="[turn]",
        handler_method="_cmd_undo",
    ),
]


def resolve_command(
    raw_text: str, scope: CommandScope | None = None
) -> ResolvedCommand | None:
    """Parse raw text, strip slash, expand aliases, and resolve against COMMAND_REGISTRY.

    Returns a ResolvedCommand if raw_text represents a recognized command within
    the requested scope, or None otherwise.
    """
    stripped = raw_text.strip()
    if not stripped.startswith("/"):
        return None

    without_slash = stripped[1:].strip()
    if not without_slash:
        return None

    parts = without_slash.split(maxsplit=1)
    token = parts[0].lower()
    args = parts[1].strip() if len(parts) > 1 else ""

    for cmd in COMMAND_REGISTRY:
        if token == cmd.name.lower() or token in (a.lower() for a in cmd.aliases):
            if scope is not None and not cmd.applies_to(scope):
                return None
            return ResolvedCommand(
                definition=cmd,
                action=cmd.action,
                raw_text=raw_text,
                command_token=token,
                args=args,
                action_arg=cmd.action_arg,
            )

    return None


def get_help_text(scope: CommandScope = CommandScope.ALL) -> str:
    """Generate canonical multi-line help text for slash commands in scope."""
    lines = ["Available Slash Commands:"]
    lines.extend(
        f"  {cmd.format_help_line()}"
        for cmd in COMMAND_REGISTRY
        if cmd.applies_to(scope)
    )
    return "\n".join(lines)


def get_command_matches(
    prefix: str, scope: CommandScope = CommandScope.ALL
) -> list[tuple[str, str]]:
    """Return [(command_with_slash, description)] matching the given prefix."""
    p = prefix.lower().strip()
    if not p.startswith("/"):
        p = f"/{p}"
    matches: list[tuple[str, str]] = []
    for cmd in COMMAND_REGISTRY:
        if not cmd.applies_to(scope):
            continue
        slash_name = f"/{cmd.name}"
        if slash_name.startswith(p):
            matches.append((slash_name, cmd.description))
        for alias in cmd.aliases:
            slash_alias = f"/{alias}"
            if slash_alias.startswith(p):
                matches.append((slash_alias, f"Alias for /{cmd.name}"))
    return matches
