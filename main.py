# Citrine
# main.py
# Purpose: Unified CLI entrypoint and subcommand router for Citrine.

from __future__ import annotations

import sys
from typing import Any

from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT

CITRINE_INSTALL_DIR = INSTALL_DIR

__all__ = [
    "CITRINE_INSTALL_DIR",
    "WORKSPACE_ROOT",
    "main",
    "run_tui",
]


def run_tui() -> None:
    """Launch the interactive terminal user interface."""
    from src.core.probes import is_tui_available
    from src.tui import TUI_DISABLED_NOTICE

    if not is_tui_available():
        print(TUI_DISABLED_NOTICE, file=sys.stderr)
        sys.exit(1)
    from src.tui.app import run_tui as _run_tui

    _run_tui()


def main() -> None:
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower().strip()
        if cmd in ("--version", "-v", "version"):
            from src.core.version import __version__

            print(f"Citrine v{__version__}")
            return
        if cmd in ("--help", "-h", "help"):
            print("Citrine: Unified Agentic System for local LLMs\n")
            print("Usage:")
            print("  citrine            Launch interactive TUI (default)")
            print("  citrine tui        Launch interactive TUI")
            print("  citrine web        Launch web server (FastAPI + React)")
            print("  citrine --version  Show version information")
            print("  citrine --help     Show this help message")
            return
        if cmd in ("web", "serve", "server"):
            from src.core.probes import is_web_available
            from src.web import WEB_DISABLED_NOTICE

            if not is_web_available():
                print(WEB_DISABLED_NOTICE, file=sys.stderr)
                sys.exit(1)
            from src.web.server import main as run_web

            run_web()
            return
        if cmd == "tui":
            run_tui()
            return

    run_tui()


def __getattr__(name: str) -> Any:
    """Preserve backwards compatibility for code importing CitrineOS from main."""
    if name == "CitrineOS":
        from src.tui.app import CitrineOS

        globals()["CitrineOS"] = CitrineOS
        return CitrineOS
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")


if __name__ == "__main__":
    main()
