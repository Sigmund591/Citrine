# Citrine v0.5.0
# src/core/paths.py
# Purpose: Single source of truth for Citrine's installation directory.
#

from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parents[2]
