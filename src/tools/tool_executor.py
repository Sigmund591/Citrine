# Citrine v0.5.0
# src/tools/tool_executor.py
# Purpose: Backward-compatibility facade re-exporting ToolRegistry and WorkspaceContext.

from __future__ import annotations

from src.tools.registry import (
    CitrineToolBox,
    ToolRegistry,
    _ToolDef,
    discover_builtin_tools,
    get_registry,
    registry,
    registry_scope,
    toolbox,
)
from src.tools.workspace_context import (
    ToolExecutor,
    WorkspaceContext,
    get_executor,
    get_workspace_context,
    session_scope,
)

__all__ = [
    "ToolRegistry",
    "CitrineToolBox",
    "_ToolDef",
    "registry",
    "toolbox",
    "discover_builtin_tools",
    "get_registry",
    "registry_scope",
    "WorkspaceContext",
    "ToolExecutor",
    "get_executor",
    "get_workspace_context",
    "session_scope",
]
