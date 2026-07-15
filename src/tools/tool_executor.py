# Citrine v0.1.5
# src/tools/tool_executor.py
# Version: 2
# Purpose: Executes allowlisted file-system tools via a typed Pydantic registry.

import inspect
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import create_model

from src.tools.code_intelligence import ASTManager
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS

# Configuration — delegate to the centralized config loader which handles
# auto-generation of config.yaml from config.default.yaml on first run.
from src.core import config as _citrine_config

config = _citrine_config.raw()

# ---------------------------------------------------------------------------
# Tool wrapper + Registry Proxy
# ---------------------------------------------------------------------------


@dataclass
class _ToolDef:
    """A registered tool: callable + pydantic argument model + metadata."""

    name: str
    description: str
    fn: Callable
    args_model: Any  # pydantic model class built from the function signature

    @property
    def parameters(self) -> dict:
        return self.args_model.model_json_schema()


class CitrineToolBox:
    """Minimal in-process tool registry: @tool decorator, pydantic argument
    validation, and JSON schema generation.

    Replaces FastMCP, which was only ever used in-process here — no MCP
    protocol, transport, or Context features. Pydantic (already a core
    dependency) generates the same argument schemas FastMCP produced
    internally; `tests/tool_arrays_dump.json` is the golden file proving the
    model-visible schemas stayed stable across the swap.
    """

    def __init__(self, title: str):
        self.title = title
        self._tools: dict[str, _ToolDef] = {}

    def tool(self, name: str, description: str = ""):
        """Decorator: register a (sync or async) function as a tool."""

        def decorator(fn: Callable) -> Callable:
            fields: dict[str, Any] = {}
            for pname, param in inspect.signature(fn).parameters.items():
                annotation = (
                    param.annotation
                    if param.annotation is not inspect.Parameter.empty
                    else Any
                )
                default = (
                    param.default
                    if param.default is not inspect.Parameter.empty
                    else ...
                )
                fields[pname] = (annotation, default)
            args_model = create_model(f"{name}Arguments", **fields)
            self._tools[name] = _ToolDef(
                name=name, description=description, fn=fn, args_model=args_model
            )
            return fn

        return decorator

    def list_tools(self) -> list[_ToolDef]:
        return list(self._tools.values())

    async def call_tool(self, name: str, args: dict) -> str:
        """Validate args against the tool's pydantic model and invoke it."""
        tool = self._tools.get(name)
        if tool is None:
            raise ValueError(f"Unknown tool: {name}")
        validated = tool.args_model(**(args or {}))
        kwargs = {k: getattr(validated, k) for k in tool.args_model.model_fields}
        result = tool.fn(**kwargs)
        if inspect.isawaitable(result):
            result = await result
        return str(result)


# NOTE: keeps the historical name `toolbox` for the `@toolbox.tool(...)` registrations
# across src/tools/builtin/.
toolbox = CitrineToolBox("Citrine Core Tools")
_global_executor = None


def get_executor() -> "ToolExecutor":
    if _global_executor is None:
        raise RuntimeError("ToolExecutor not initialized")
    return _global_executor


class ToolRegistry:
    """In-process tool registry over CitrineToolBox.

    The `unlocked_tools` set is initialized from DEFAULT_UNLOCKED_TOOLS (the canonical
    allowlist in tool_allowlist.py) and can be expanded at runtime via unlock_tool().
    """

    def __init__(self):
        # Mutable per-session copy: unlock_tool() adds to this at runtime.
        self.unlocked_tools: set[str] = set(DEFAULT_UNLOCKED_TOOLS)
        # Newly unlocked tool names since the last drain_unlock_events() call.
        # The agent loop drains this after each dispatch to attach unlocks to
        # the tool's history entry as structured data (no text-marker parsing).
        self._unlock_events: list[str] = []

    def unlock_tool(self, name: str):
        if name not in self.unlocked_tools:
            self._unlock_events.append(name)
        self.unlocked_tools.add(name)

    def drain_unlock_events(self) -> list[str]:
        """Return tools unlocked since the last drain, clearing the buffer."""
        events, self._unlock_events = self._unlock_events, []
        return events

    def clear_discovered_tools(self) -> None:
        """Reset the discovered tools set for a new agent turn by reverting to defaults."""
        self.unlocked_tools = set(DEFAULT_UNLOCKED_TOOLS)
        self._unlock_events.clear()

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
            for t in toolbox.list_tools()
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
            return await toolbox.call_tool(name, raw_args)
        except Exception as e:
            return f"[ERROR] Execution failed: {e}"

    def discover_builtin_tools(self):
        discover_builtin_tools()


registry = ToolRegistry()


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
