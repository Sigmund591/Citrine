# Citrine v0.0.2
# src/ui/theme.py
# Version: 1
# Purpose: Centralized design tokens for the Textual TUI and Rich markup.

_DEEP = "#16161e"
_SURFACE = "#1f2335"
_SURFACE_HOVER = "#292e42"
_AMBER = "#ff9e64"
_VIOLET = "#bb9af7"
_CYAN = "#7aa2f7"
_GREEN = "#9ece6a"
_RED = "#f7768e"
_YELLOW = "#e0af68"
_DIM = "#565f89"
_RULE = "#3b4261"
_TEXT = "#c0caf5"

# Semantic roles
BG = _DEEP
PANEL = _SURFACE
ELEVATED = _SURFACE_HOVER
BORDER = _RULE
TEXT = _TEXT
TEXT_DIM = _DIM

PRIMARY = _AMBER
ACCENT = _CYAN
SUCCESS = _GREEN
WARNING = _YELLOW
DANGER = _RED
THINKING = _VIOLET

def status_color(ratio: float) -> str:
    """Single source of truth for healthy→critical gradients (TPS, ctx, budget)."""
    if ratio < 0.60: return SUCCESS
    if ratio < 0.85: return WARNING
    return DANGER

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
        return SUCCESS, "●"
    if p == "dreaming":
        return THINKING, "✦"
    if p.startswith("streaming"):
        return ACCENT, "▶"
    if p.startswith("thinking"):
        return WARNING, "◐"
    if p.startswith("executing") or p.startswith("formatting"):
        return PRIMARY, "⚙"
    if p.startswith("finalizing"):
        return ACCENT, "✓"
    return PRIMARY, "◑"
