#!/usr/bin/env python
"""
Citrine TUI Web Server Launcher
Hosts the main Citrine Textual App locally at http://127.0.0.1:8000.
Used for visual/interactive UI testing with browser subagents.
"""

import sys
from pathlib import Path

# Add project root to sys.path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

from textual_serve.server import Server

venv_python = str(project_root / ".venv" / "bin" / "python")
app_path = str(project_root / "main.py")

# Ensure virtual env python exists
if not Path(venv_python).exists():
    venv_python = sys.executable

server = Server(f"{venv_python} {app_path}", host="127.0.0.1", port=8000)
print("Starting Citrine TUI Web Server on http://127.0.0.1:8000 ...")
server.serve()
