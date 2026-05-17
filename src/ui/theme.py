# Citrine v0.0.1
# src/ui/theme.py
# Version: 1
# Purpose: Centralized design tokens for the Textual TUI and Rich markup.

DEEP = "#16161e"
SURFACE = "#1f2335"
SURFACE_HOVER = "#292e42"
AMBER = "#ff9e64"
VIOLET = "#bb9af7"
CYAN = "#7aa2f7"
GREEN = "#9ece6a"
RED = "#f7768e"
YELLOW = "#e0af68"
DIM = "#565f89"
RULE = "#3b4261"
TEXT = "#c0caf5"


def phase_style(phase: str) -> tuple[str, str]:
    """
    Map a phase string to (color_hex, icon).

    Single source of truth for both StatusBar and AgentStatePanel so the same
    phase reads the same color in both places. Icons here are the static
    "sidebar" icons; StatusBar substitutes its spinner icon when not idle.

    Tolerant of phase strings that carry suffixes ("Executing read_file",
    "Thinking..."): we match on a normalized prefix.
    """
    p = phase.lower().strip()
    if p == "idle":
        return GREEN, "●"
    if p == "dreaming":
        return VIOLET, "✦"
    if p.startswith("streaming"):
        return CYAN, "▶"
    if p.startswith("thinking"):
        return YELLOW, "◐"
    if p.startswith("executing") or p.startswith("formatting"):
        return AMBER, "⚙"
    if p.startswith("finalizing"):
        return CYAN, "✓"
    return AMBER, "◑"
