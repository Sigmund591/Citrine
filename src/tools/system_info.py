# Citrine v0.5.0
# src/tools/system_info.py
# Purpose: Binds the interface-agnostic core probes to the live tool registry so the
#          TUI and web gateway report identical capability state.

from pathlib import Path
from typing import Any

from src.core import probes
from src.tools.tool_executor import registry

__all__ = ["get_system_info"]


def get_system_info(workspace_root: Path | None = None, install_dir: Path | None = None) -> dict[str, Any]:
    registry.discover_builtin_tools()
    return probes.get_system_info(workspace_root, install_dir, registry=registry)
