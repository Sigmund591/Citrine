# Citrine v0.1.5
# src/core/commands.py
from dataclasses import dataclass
from typing import Tuple


@dataclass
class CommandDef:
    name: str
    description: str
    aliases: Tuple[str, ...]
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
    CommandDef("home", "Return to the main menu (Dashboard)", ("h", "home"), "_cmd_home"),
]
