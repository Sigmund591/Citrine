# Citrine v0.1.0
# src/tools/tool_executor.py
# Version: 1
# Purpose: Executes allowlisted file-system tools via a typed Pydantic registry.

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from src.tools.code_intelligence import ASTManager

# Configuration
try:
    import yaml

    CONFIG_PATH = Path(os.getenv("CITRINE_CONFIG_PATH", ".citrine/config.yaml"))
    with open(CONFIG_PATH, "r") as f:
        config = yaml.safe_load(f)
except Exception:
    config = {}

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
    def __init__(self):
        self.unlocked_tools = {
            "read_file",
            "write_file",
            "list_dir",
            "stat_file",
            "patch_file",
            "rename_file",
            "delete_file",
            "mkdir",
            "apply_edits",
            "recall_past_session",
            "remember_fact",
            "update_scratchpad",
            "type_check_file",
            "session_search",
            "list_skills",
            "load_skill",
            "list_workspaces",
            "get_project_outline",
            "find_function_references",
            "find_class_references",
            "get_file_outline",
            "read_symbol",
            "get_imports",
            "get_imported_by",
            "semantic_search",
            "sync_semantic_index",
            "grep",
            "find",
            "get_env",
            "run_bash_command",
            "run_python_snippet",
            "git_log",
            "git_blame",
            "git_commit",
            "get_git_status",
            "get_git_diff",
            "web_search",
            "fetch_url",
            "fetch_urls",
        }

    def unlock_tool(self, name: str):
        self.unlocked_tools.add(name)

    def get_litellm_tools(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": getattr(t, "parameters", {}),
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

    for _, module_name, _ in pkgutil.iter_modules(src.tools.builtin.__path__):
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
