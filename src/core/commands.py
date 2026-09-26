# Citrine v0.5.0
# src/core/commands.py
from dataclasses import dataclass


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
