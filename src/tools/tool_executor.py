# Citrine v0.3.0
# src/tools/tool_executor.py
# Purpose: Backward-compatibility facade re-exporting ToolRegistry and WorkspaceContext.

from __future__ import annotations

from src.tools.registry import (
    ToolRegistry,
    CitrineToolBox,
    _ToolDef,
    registry,
    toolbox,
    discover_builtin_tools,
)
from src.tools.workspace_context import (
    WorkspaceContext,
    ToolExecutor,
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
    "WorkspaceContext",
    "ToolExecutor",
    "get_executor",
    "get_workspace_context",
    "session_scope",
]
