# Citrine v0.5.0
# src/web/__main__.py
# Purpose: Allow `python -m src.web` to start the web server with missing-dependency handling.

import sys

from src.web import WEB_DISABLED_NOTICE, is_web_available


def main() -> None:
    if not is_web_available():
        print(WEB_DISABLED_NOTICE, file=sys.stderr)
        sys.exit(1)
    from src.web.server import main as run_server

    run_server()


if __name__ == "__main__":
    main()
