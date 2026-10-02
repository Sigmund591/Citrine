# Citrine
# src/tui/theme.py
# Purpose: Centralized design tokens for the Textual TUI and Rich markup.
#          All color values live here — widgets and TCSS reference these tokens.
#

# ─── Multi-Theme Palettes ───────────────────────────────────────────────────
THEMES: dict[str, dict[str, str]] = {
    # ─── Alchemical Themes ───────────────────────────────────────────────────
    "rubedo": {
        "bg": "#18080d",
        "panel": "#240c14",
        "elevated": "#35121e",
        "elevated_bright": "#481829",
        "primary": "#ff385c",
        "primary_dim": "#c42743",
        "accent": "#f5a623",
        "accent_dim": "#b87914",
        "thinking": "#e056fd",
        "success": "#2ed573",
        "success_dim": "#1fa355",
        "danger": "#ff4757",
        "danger_dim": "#c72f3d",
        "warning": "#ffa502",
        "warning_dim": "#bf7c00",
        "dim": "#a86e7a",
        "rule": "#4d1a29",
        "rule_subtle": "#33111c",
        "text": "#fce8ec",
        "text_bright": "#ffffff",
        "focus": "#ff385c",
    },
    "albedo": {
        "bg": "#f0f2f7",
        "panel": "#ffffff",
        "elevated": "#e4e7ee",
        "elevated_bright": "#d8dce6",
        "primary": "#2563eb",
        "primary_dim": "#1d4ed8",
        "accent": "#059669",
        "accent_dim": "#047857",
        "thinking": "#7c3aed",
        "success": "#16a34a",
        "success_dim": "#15803d",
        "danger": "#dc2626",
        "danger_dim": "#b91c1c",
        "warning": "#d97706",
        "warning_dim": "#b45309",
        "dim": "#64748b",
        "rule": "#cbd5e1",
        "rule_subtle": "#e2e8f0",
        "text": "#1e293b",
        "text_bright": "#0f172a",
        "focus": "#2563eb",
    },
    "nigredo": {
        "bg": "#060608",
        "panel": "#0f0f14",
        "elevated": "#181822",
        "elevated_bright": "#222230",
        "primary": "#9d72ff",
        "primary_dim": "#7849e0",
        "accent": "#38bdf8",
        "accent_dim": "#0284c7",
        "thinking": "#e879f9",
        "success": "#34d399",
        "success_dim": "#10b981",
        "danger": "#f43f5e",
        "danger_dim": "#be123c",
        "warning": "#fbbf24",
        "warning_dim": "#d97706",
        "dim": "#7c7c94",
        "rule": "#272738",
        "rule_subtle": "#1a1a26",
        "text": "#dedee8",
        "text_bright": "#f5f5fa",
        "focus": "#9d72ff",
    },
    "smaragdina": {
        "bg": "#06180e",
        "panel": "#0c2617",
        "elevated": "#143d26",
        "elevated_bright": "#1d5234",
        "primary": "#00f59b",
        "primary_dim": "#00b874",
        "accent": "#fbbf24",
        "accent_dim": "#d97706",
        "thinking": "#a78bfa",
        "success": "#00f59b",
        "success_dim": "#00b874",
        "danger": "#f87171",
        "danger_dim": "#dc2626",
        "warning": "#fbbf24",
        "warning_dim": "#d97706",
        "dim": "#6b9e80",
        "rule": "#1b4e33",
        "rule_subtle": "#103521",
        "text": "#d1fae5",
        "text_bright": "#f0fdf4",
        "focus": "#00f59b",
    },
    # ─── Developer Themes ────────────────────────────────────────────────────
    "tokyo-night": {
        "bg": "#13111c",
        "panel": "#1a1b2e",
        "elevated": "#252740",
        "elevated_bright": "#2f3146",
        "primary": "#ff9e64",
        "primary_dim": "#c47a4a",
        "accent": "#7aa2f7",
        "accent_dim": "#5a7ec4",
        "thinking": "#bb9af7",
        "success": "#9ece6a",
        "success_dim": "#7aab52",
        "danger": "#f7768e",
        "danger_dim": "#c45e72",
        "warning": "#e0af68",
        "warning_dim": "#b88f54",
        "dim": "#737ca8",
        "rule": "#3b4261",
        "rule_subtle": "#2d3351",
        "text": "#c0caf5",
        "text_bright": "#dce0f5",
        "focus": "#ff9e64",
    },
    "catppuccin-mocha": {
        "bg": "#181825",
        "panel": "#1e1e2e",
        "elevated": "#313244",
        "elevated_bright": "#45475a",
        "primary": "#cba6f7",       # Signature Catppuccin Mauve
        "primary_dim": "#9d7cd8",
        "accent": "#89dceb",        # Signature Catppuccin Sky
        "accent_dim": "#63a9b8",
        "thinking": "#b4befe",      # Signature Catppuccin Lavender
        "success": "#a6e3a1",
        "success_dim": "#7eb37a",
        "danger": "#f38ba8",
        "danger_dim": "#c06b83",
        "warning": "#f9e2af",
        "warning_dim": "#c4b187",
        "dim": "#9399b2",
        "rule": "#45475a",
        "rule_subtle": "#313244",
        "text": "#cdd6f4",
        "text_bright": "#f5e0dc",
        "focus": "#cba6f7",
    },
    "nord": {
        "bg": "#242933",
        "panel": "#2e3440",
        "elevated": "#3b4252",
        "elevated_bright": "#434c5e",
        "primary": "#88c0d0",       # Signature Frost Cyan
        "primary_dim": "#6597a6",
        "accent": "#81a1c1",        # Frost Ice Blue
        "accent_dim": "#5e7f9e",
        "thinking": "#b48ead",      # Aurora Purple
        "success": "#a3be8c",
        "success_dim": "#7d946b",
        "danger": "#bf616a",
        "danger_dim": "#994a52",
        "warning": "#ebcb8b",
        "warning_dim": "#b89e68",
        "dim": "#7b88a1",
        "rule": "#434c5e",
        "rule_subtle": "#3b4252",
        "text": "#d8dee9",
        "text_bright": "#eceff4",
        "focus": "#88c0d0",
    },
    "dracula": {
        "bg": "#1e1f29",
        "panel": "#282a36",
        "elevated": "#383a4c",
        "elevated_bright": "#44475a",
        "primary": "#ff79c6",       # Signature Neon Pink
        "primary_dim": "#c95499",
        "accent": "#8be9fd",        # Electric Cyan
        "accent_dim": "#65b4c4",
        "thinking": "#bd93f9",      # Dracula Purple
        "success": "#50fa7b",
        "success_dim": "#3ec45f",
        "danger": "#ff5555",
        "danger_dim": "#c93e3e",
        "warning": "#ffb86c",
        "warning_dim": "#c98f51",
        "dim": "#8b97bc",
        "rule": "#44475a",
        "rule_subtle": "#343746",
        "text": "#f8f8f2",
        "text_bright": "#ffffff",
        "focus": "#ff79c6",
    },
    "gruvbox-dark": {
        "bg": "#1d2021",
        "panel": "#282828",
        "elevated": "#3c3836",
        "elevated_bright": "#504945",
        "primary": "#fe8019",       # Gruvbox Retro Orange
        "primary_dim": "#c76410",
        "accent": "#8ec07c",        # Gruvbox Aqua
        "accent_dim": "#6a965d",
        "thinking": "#d3869b",      # Gruvbox Purple
        "success": "#b8bb26",
        "success_dim": "#8f921a",
        "danger": "#fb4934",
        "danger_dim": "#c43422",
        "warning": "#fabd2f",
        "warning_dim": "#c2911f",
        "dim": "#a89984",
        "rule": "#504945",
        "rule_subtle": "#3c3836",
        "text": "#ebdbb2",
        "text_bright": "#fbf1c7",
        "focus": "#fe8019",
    },
    "rose-pine": {
        "bg": "#14121d",
        "panel": "#191724",
        "elevated": "#1f1d2e",
        "elevated_bright": "#26233a",
        "primary": "#eb6f92",       # Signature Love Rose
        "primary_dim": "#b85470",
        "accent": "#9ccfd8",        # Foam Teal
        "accent_dim": "#749ea5",
        "thinking": "#c4a7e7",      # Iris Lavender
        "success": "#56949f",       # Pine
        "success_dim": "#3e6e76",
        "danger": "#eb6f92",
        "danger_dim": "#b85470",
        "warning": "#f6c177",       # Gold
        "warning_dim": "#bf9456",
        "dim": "#908caa",
        "rule": "#393552",
        "rule_subtle": "#26233a",
        "text": "#e0def4",
        "text_bright": "#f2f0ff",
        "focus": "#eb6f92",
    },
    "one-dark": {
        "bg": "#1e2227",
        "panel": "#282c34",
        "elevated": "#323842",
        "elevated_bright": "#3e4451",
        "primary": "#61afef",       # Signature Atom Blue
        "primary_dim": "#4581b2",
        "accent": "#56b6c2",        # One Dark Cyan
        "accent_dim": "#3e8790",
        "thinking": "#c678dd",      # One Dark Purple
        "success": "#98c379",
        "success_dim": "#739a58",
        "danger": "#e06c75",
        "danger_dim": "#b04f56",
        "warning": "#e5c07b",
        "warning_dim": "#b3945a",
        "dim": "#828b9c",
        "rule": "#3e4451",
        "rule_subtle": "#2c313a",
        "text": "#abb2bf",
        "text_bright": "#e6edf3",
        "focus": "#61afef",
    },
}

# Backward compatibility alias
THEMES["emerald-tablet"] = THEMES["smaragdina"]

DEFAULT_THEME = "tokyo-night"


def get_theme_palette(theme_name: str | None = None) -> dict[str, str]:
    """Retrieve theme tokens by name, falling back to DEFAULT_THEME."""
    if not theme_name or theme_name not in THEMES:
        return THEMES[DEFAULT_THEME]
    return THEMES[theme_name]


# Default active palette (Tokyo Night–inspired, refined)
_ACTIVE = THEMES[DEFAULT_THEME]

# ─── Semantic Roles ────────────────────────────────────────────────────────
BG = _ACTIVE["bg"]
PANEL = _ACTIVE["panel"]
ELEVATED = _ACTIVE["elevated"]
ELEVATED_BRIGHT = _ACTIVE["elevated_bright"]
BORDER = _ACTIVE["rule"]
BORDER_SUBTLE = _ACTIVE["rule_subtle"]
TEXT = _ACTIVE["text"]
TEXT_BRIGHT = _ACTIVE["text_bright"]
TEXT_DIM = _ACTIVE["dim"]

PRIMARY = _ACTIVE["primary"]
PRIMARY_DIM = _ACTIVE["primary_dim"]
ACCENT = _ACTIVE["accent"]
ACCENT_DIM = _ACTIVE["accent_dim"]
SUCCESS = _ACTIVE["success"]
SUCCESS_DIM = _ACTIVE["success_dim"]
WARNING = _ACTIVE["warning"]
WARNING_DIM = _ACTIVE["warning_dim"]
DANGER = _ACTIVE["danger"]
DANGER_DIM = _ACTIVE["danger_dim"]
THINKING = _ACTIVE["thinking"]
FOCUS = _ACTIVE["focus"]  # Single source of truth for keyboard-focus indicators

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
    if p.startswith("surveying"):
        return PRIMARY, "◑"
    return PRIMARY, "◑"
