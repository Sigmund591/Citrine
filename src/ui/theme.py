# Citrine v0.2.0
# src/ui/theme.py
# Purpose: Centralized design tokens for the Textual TUI and Rich markup.
#          All color values live here — widgets and TCSS reference these tokens.
#
# Owns:
#   - Raw palette constants (Tokyo Night–inspired).
#   - Semantic role aliases (PRIMARY, ACCENT, SUCCESS, etc.).
#   - Semantic icon constants (ICON_SUCCESS, ICON_TOOL, etc.).
#   - status_color() and phase_style() helpers.
#
# Does NOT own:
#   - TCSS stylesheet (citrine.tcss).
#   - Widget composition or layout.

# ─── Raw Palette (Tokyo Night–inspired, refined) ───────────────────────────
_DEEP = "#13111c"          # Deepest background — darker for contrast
_SURFACE = "#1a1b2e"       # Panel backgrounds
_SURFACE_HOVER = "#252740" # Elevated/hover surfaces
_SURFACE_BRIGHT = "#2f3146" # Bright surface for active selections

_AMBER = "#ff9e64"         # Primary brand / accent
_AMBER_DIM = "#c47a4a"     # Subdued amber for borders
_VIOLET = "#bb9af7"        # Thinking / reasoning
_CYAN = "#7aa2f7"          # Links / accent elements
_CYAN_DIM = "#5a7ec4"      # Subdued cyan
_GREEN = "#9ece6a"         # Success / user
_GREEN_DIM = "#7aab52"     # Subdued green
_RED = "#f7768e"           # Errors / danger
_RED_DIM = "#c45e72"       # Subdued red
_YELLOW = "#e0af68"        # Warnings
_YELLOW_DIM = "#b88f54"    # Subdued yellow

# NOTE: was #565f89 (~3.0:1 against _DEEP) — failed WCAG AA (4.5:1) for normal
# text. #737ca8 keeps the same muted blue-gray hue but resolves to ~4.6:1.
_DIM = "#737ca8"           # Muted / secondary text
_RULE = "#3b4261"          # Borders / rules
_RULE_SUBTLE = "#2d3351"   # Very subtle borders
_TEXT = "#c0caf5"          # Primary text
_TEXT_BRIGHT = "#dce0f5"   # Bright text for headers

# ─── Semantic Roles ────────────────────────────────────────────────────────
BG = _DEEP
PANEL = _SURFACE
ELEVATED = _SURFACE_HOVER
ELEVATED_BRIGHT = _SURFACE_BRIGHT
BORDER = _RULE
BORDER_SUBTLE = _RULE_SUBTLE
TEXT = _TEXT
TEXT_BRIGHT = _TEXT_BRIGHT
TEXT_DIM = _DIM

PRIMARY = _AMBER
PRIMARY_DIM = _AMBER_DIM
ACCENT = _CYAN
ACCENT_DIM = _CYAN_DIM
SUCCESS = _GREEN
SUCCESS_DIM = _GREEN_DIM
WARNING = _YELLOW
WARNING_DIM = _YELLOW_DIM
DANGER = _RED
DANGER_DIM = _RED_DIM
THINKING = _VIOLET
FOCUS = _AMBER  # Single source of truth for keyboard-focus indicators

# ─── Semantic Icons ────────────────────────────────────────────────────────
ICON_SUCCESS = "✓"
ICON_ERROR = "✗"
ICON_WARNING = "⚠"
ICON_INFO = "•"
ICON_TOOL = "⚙"
ICON_THINKING = "◐"
ICON_STREAMING = "▸"
ICON_IDLE = "●"
ICON_MEMORY = "◆"
ICON_USER = "◇"
ICON_TURN = "❯"
ICON_WORK = "⧫"


def status_color(ratio: float) -> str:
    """Single source of truth for healthy→critical gradients (TPS, ctx, budget)."""
    if ratio < 0.60:
        return SUCCESS
    if ratio < 0.85:
        return WARNING
    return DANGER


def phase_style(phase: str) -> tuple[str, str]:
    """
    Map a phase string to (color_hex, icon).

    Single source of truth for the StatusBar so the phase reads the correct
    color. Icons here are the static "sidebar" icons; StatusBar substitutes
    its spinner icon when not idle.

    Tolerant of phase strings that carry suffixes ("Executing read_file",
    "Thinking..."): we match on a normalized prefix.
    """
    p = phase.lower().strip()
    if p == "idle":
        return SUCCESS, ICON_IDLE
    if p == "dreaming":
        return THINKING, "✦"
    if p.startswith("streaming") or p.startswith("generating"):
        return ACCENT, ICON_STREAMING
    if p.startswith("thinking"):
        return WARNING, ICON_THINKING
    if p.startswith("executing") or p.startswith("formatting") or p.startswith("preparing"):
        return PRIMARY, ICON_TOOL
    if p.startswith("finalizing"):
        return ACCENT, ICON_SUCCESS
    if p.startswith("indexing") or p.startswith("searching") or p.startswith("compressing"):
        return THINKING, "◑"
    if p.startswith("connecting") or p.startswith("loading"):
        return ACCENT_DIM, "◑"
    if p.startswith("summarizing"):
        return THINKING, "◑"
    if p.startswith("surveying"):
        return PRIMARY, "◑"
    return PRIMARY, "◑"
