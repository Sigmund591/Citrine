# Citrine v0.2.0
# src/core/paths.py
# Version: 1
# Purpose: Single source of truth for Citrine's installation directory.
#
# Owns:
#   - INSTALL_DIR: the resolved path to the project root (where main.py lives).
#
# Does NOT own:
#   - The user's workspace root (ToolExecutor.workspace_root — runtime config).
#   - Any runtime configuration (config.py owns that).

from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parents[2]
