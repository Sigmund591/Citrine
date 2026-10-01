# Citrine v0.5.0
# src/tui/__main__.py
# Purpose: Allow `python -m src.tui` to launch the interactive terminal UI with missing-dependency handling.

import sys

from src.tui import TUI_DISABLED_NOTICE, is_tui_available


def main() -> None:
    if not is_tui_available():
        print(TUI_DISABLED_NOTICE, file=sys.stderr)
        sys.exit(1)
    from src.tui.app import run_tui

    run_tui()


if __name__ == "__main__":
    main()
