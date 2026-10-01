# Citrine v0.5.0
# src/tui/__init__.py
# Purpose: Interactive terminal user interface package.

from __future__ import annotations

from typing import Any

from src.core.probes import is_tui_available

TUI_DISABLED_NOTICE = (
    "[ERROR] Citrine TUI requires 'textual'.\n"
    "Install via: pip install citrine[tui]"
)

__all__ = [
    "CitrineOS",
    "TUI_DISABLED_NOTICE",
    "is_tui_available",
    "run_tui",
]


def __getattr__(name: str) -> Any:
    if name in ("CitrineOS", "run_tui"):
        if not is_tui_available():
            raise ImportError(TUI_DISABLED_NOTICE)
        from src.tui import app

        return getattr(app, name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
