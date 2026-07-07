# Citrine v0.1.5
# src/tools/tool_executor.py
# Version: 1
# Purpose: Executes allowlisted file-system tools via a typed Pydantic registry.

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from src.tools.code_intelligence import ASTManager
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS

# Configuration — delegate to the centralized config loader which handles
# auto-generation of config.yaml from config.default.yaml on first run.
from src.core import config as _citrine_config

config = _citrine_config.raw()

# ---------------------------------------------------------------------------
# Tool wrapper + Registry Proxy
# ---------------------------------------------------------------------------

mcp = FastMCP("Citrine Core Tools")
_global_executor = None


def get_executor() -> "ToolExecutor":
    if _global_executor is None:
        raise RuntimeError("ToolExecutor not initialized")
    return _global_executor


class _LegacyRegistryProxy:
    """Boot-time tool registry used before the MCP client connects.

    This proxy is replaced by MCPClientManager after on_mount(). It exists so the
    tool dispatch path in main.py works before the MCP subprocess is fully alive.

    The `unlocked_tools` set is initialised from DEFAULT_UNLOCKED_TOOLS (the canonical
    allowlist in tool_allowlist.py) and can be expanded at runtime via unlock_tool().
    mcp_server.py reads from the same constant to mark locked tools at server startup,
    ensuring both sides agree on which tools are available by default.
    """

    def __init__(self):
        # Mutable per-session copy: unlock_tool() adds to this at runtime.
        self.unlocked_tools: set[str] = set(DEFAULT_UNLOCKED_TOOLS)

    def unlock_tool(self, name: str):
        self.unlocked_tools.add(name)

    def get_litellm_tools(self):
        def _clean_schema(schema, is_root=False):
            if not isinstance(schema, dict):
                return schema
            cleaned = {}
            for k, v in schema.items():
                if k in ("title", "default"):
                    continue
                if is_root and k == "type" and v == "object":
                    continue
                if k == "anyOf" and isinstance(v, list):
                    non_null = [t for t in v if isinstance(t, dict) and t.get("type") != "null"]
                    if len(non_null) == 1:
                        cleaned.update(_clean_schema(non_null[0], is_root=False))
                        continue
                if isinstance(v, dict):
                    cleaned[k] = _clean_schema(v, is_root=False)
                elif isinstance(v, list):
                    cleaned[k] = [_clean_schema(i, is_root=False) if isinstance(i, dict) else i for i in v]
                else:
                    cleaned[k] = v
            return cleaned

        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": _clean_schema(getattr(t, "parameters", {}), is_root=True),
                },
            }
            for t in mcp._tool_manager.list_tools()
            if t.name in self.unlocked_tools
        ]

    async def dispatch(self, name: str, raw_args: dict | str) -> str:
        if isinstance(raw_args, str):
            import json

            try:
                raw_args = json.loads(raw_args) if raw_args else {}
            except json.JSONDecodeError as e:
                return f"[TOOL ERROR] Invalid JSON arguments: {e}"
        try:
            if not isinstance(raw_args, dict):
                raw_args = {}
            res = await mcp.call_tool(name, raw_args)

            # FastMCP returns a list of contents or a tuple
            if isinstance(res, tuple):
                content = res[0]
            else:
                content = res

            if isinstance(content, list) and len(content) > 0:
                return getattr(content[0], "text", str(content[0]))
            return str(content)
        except Exception as e:
            return f"[ERROR] Execution failed: {e}"

    def discover_builtin_tools(self):
        discover_builtin_tools()


registry = _LegacyRegistryProxy()


def discover_builtin_tools():
    """Dynamically imports everything in src/tools/builtin/"""
    import importlib
    import pkgutil
    import src.tools.builtin

    for _, module_name, _ in pkgutil.iter_modules(getattr(src.tools.builtin, "__path__", [])):
        importlib.import_module(f"src.tools.builtin.{module_name}")


# ---------------------------------------------------------------------------
# ToolExecutor — file-system context
# ---------------------------------------------------------------------------


class ToolExecutor:
    """
    Workspace-confined file-system context. Passed to tools as `context`.
    """

    def __init__(
        self, workspace_root: "str | Path", install_dir: "str | Path", kernel=None
    ):
        global _global_executor
        self.workspace_root = Path(workspace_root).resolve()
        self.install_dir = Path(install_dir).resolve()
        self.session_id: str | None = None
        self.session_dir: Path | None = None

        self.ast_manager = ASTManager(self.workspace_root)
        from src.memory.semantic_search import SemanticSearchManager

        self.semantic_manager = SemanticSearchManager(self.workspace_root, kernel)

        _global_executor = self

    def _resolve_path(self, rel_path: str) -> Path:
        if not rel_path:
            raise ValueError("Path argument must not be empty.")
        resolved = (self.workspace_root / rel_path).resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise ValueError(
                f"Path traversal denied: '{rel_path}' resolves outside workspace root."
            )

        # Protect critical system files from agent tampering
        try:
            rel_to_workspace = resolved.relative_to(self.workspace_root)
            parts = rel_to_workspace.parts

            # Block AGENTS.md at root (we don't want agents modifying project rules arbitrarily)
            if parts and len(parts) == 1 and parts[0] == "AGENTS.md":
                raise ValueError(
                    f"Access denied: '{rel_path}' is a protected system file invisible to the agent."
                )

            # Block writes to the global installation if somehow they escape
            if resolved.is_relative_to(
                self.install_dir
            ) and not resolved.is_relative_to(self.workspace_root):
                raise ValueError(
                    "Access denied: Cannot modify Citrine installation files."
                )
        except ValueError as e:
            if "Access denied" in str(e):
                raise

        return resolved
