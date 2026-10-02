# Citrine
# src/core/version.py
# Purpose: Single source of truth for Citrine package versioning.

from __future__ import annotations

import tomllib
from pathlib import Path

_FALLBACK_VERSION = "0.6.3"


def _resolve_version() -> str:
    # 1. Try reading pyproject.toml directly from workspace root if available
    try:
        pyproject_path = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
        if pyproject_path.is_file():
            with open(pyproject_path, "rb") as f:
                data = tomllib.load(f)
            v = data.get("project", {}).get("version")
            if v:
                return str(v)
    except Exception:
        pass

    # 2. Try installed package metadata
    try:
        from importlib.metadata import version

        return version("citrine")
    except Exception:
        pass

    return _FALLBACK_VERSION


__version__ = _resolve_version()
VERSION = __version__

__all__ = ["VERSION", "__version__"]
