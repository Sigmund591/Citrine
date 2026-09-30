# Citrine v0.5.0
# src/core/paths.py
# Purpose: Single source of truth for Citrine's installation and workspace paths.
#
# Owns:
#   - INSTALL_DIR: Canonical project root directory.
#   - WORKSPACE_ROOT: Canonical workspace directory (defaults to cwd or CITRINE_WORKSPACE_ROOT).

from __future__ import annotations

import os
from pathlib import Path

INSTALL_DIR: Path = Path(__file__).resolve().parents[2]


def get_workspace_root() -> Path:
    """Return the configured workspace root, defaulting to cwd or CITRINE_WORKSPACE_ROOT."""
    env_root = os.environ.get("CITRINE_WORKSPACE_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path.cwd().resolve()


WORKSPACE_ROOT: Path = get_workspace_root()

__all__ = ["INSTALL_DIR", "WORKSPACE_ROOT", "get_workspace_root"]
