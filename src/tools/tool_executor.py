# Citrine v0.2.0
# src/tools/tool_executor.py
# Purpose: Workspace-confined tool registry and execution context.

from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from pydantic import create_model

from src.tools.code_intelligence import ASTManager
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS
from src.core.workspace_manifest import ToolPolicy

if TYPE_CHECKING:
    from src.tools.providers.mcp_provider import MCPProvider


# ---------------------------------------------------------------------------
# Tool definition + Registry
# ---------------------------------------------------------------------------


@dataclass
class _ToolDef:
    """A registered tool: callable + pydantic argument model + metadata."""

    name: str
    description: str
    fn: Callable
    args_model: Any  # pydantic model class built from the function signature
    parameters: dict | None = None  # JSON schema, computed once at registration time

    def __post_init__(self):
        if self.parameters is None:
            self.parameters = self.args_model.model_json_schema()


class ToolRegistry:
    """In-process tool registry managing native tools and optional MCP providers.

    Native tools are first-class and registered via `@toolbox.tool(...)` (or `@registry.tool(...)`).
    Dispatches native tools in O(1) time and falls back to MCP servers when unmatched.
    """

    def __init__(self, title: str = "Citrine Core Tools"):
        self.title = title
        self._native_tools: dict[str, _ToolDef] = {}
        self._mcp_providers: list[MCPProvider] = []

        # _base_unlocked is the effective starting set after applying workspace
        # tool policy. It is computed once in initialize() and used by
        # clear_discovered_tools() to reset between turns.
        self._base_unlocked: set[str] = set(DEFAULT_UNLOCKED_TOOLS)
        # Mutable per-session copy: unlock_tool() adds to this at runtime.
        self.unlocked_tools: set[str] = set(DEFAULT_UNLOCKED_TOOLS)
        # Newly unlocked tool names since the last drain_unlock_events() call.
        self._unlock_events: list[str] = []
        self._initialized = False

    def tool(self, name: str, description: str = ""):
        """Decorator: register a (sync or async) function as a native tool."""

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
            self._native_tools[name] = _ToolDef(
                name=name, description=description, fn=fn, args_model=args_model
            )
            return fn

        return decorator

    def list_tools(self) -> list[_ToolDef]:
        """List all native tool definitions."""
        return list(self._native_tools.values())

    async def call_tool(self, name: str, args: dict) -> str:
        """Validate args against the native tool's pydantic model and invoke it."""
        tool = self._native_tools.get(name)
        if tool is None:
            raise ValueError(f"Unknown tool: {name}")
        validated = tool.args_model(**(args or {}))
        kwargs = {k: getattr(validated, k) for k in tool.args_model.model_fields}
        result = tool.fn(**kwargs)
        if inspect.isawaitable(result):
            result = await result
        return str(result)

    def register_mcp_provider(self, provider: MCPProvider) -> None:
        """Register an external MCP tool provider."""
        self._mcp_providers.append(provider)

    # Backward-compatible alias
    register_provider = register_mcp_provider

    async def initialize(self, workspace_root: Path | None = None) -> None:
        """Initialize all MCP providers and load workspace manifest."""
        if self._initialized:
            return

        from src.core import config as citrine_config
        from src.tools.providers.mcp_provider import MCPProvider

        # ── Load workspace manifest ────────────────────────────────────
        mcp_servers: list[dict] = []
        if workspace_root is not None:
            from pathlib import Path as _Path
            from src.core import workspace_manifest

            manifest = workspace_manifest.load(_Path(workspace_root))
            self.apply_tool_policy(manifest.tool_policy)
            mcp_servers = manifest.mcp_servers

        # Fallback: global config if workspace manifest had no MCP section
        if not mcp_servers:
            mcp_servers = citrine_config.get("mcp.servers", [])

        for server in mcp_servers:
            name = server.get("name")
            command = server.get("command")
            args = server.get("args", [])
            if name and command:
                self.register_mcp_provider(MCPProvider(name, command, args))

        # Initialize all registered MCP providers
        if self._mcp_providers:
            await asyncio.gather(*(p.initialize() for p in self._mcp_providers))
        self._initialized = True

    def apply_tool_policy(self, policy: ToolPolicy) -> None:
        """Apply a workspace tool policy to narrow the default unlocked set.

        Called once during initialize(). final_answer is always included
        as a safety invariant (the agent must be able to terminate).
        """
        if policy.mode == "allow":
            base = set(policy.names) | {"final_answer"}
        elif policy.mode == "deny":
            base = set(DEFAULT_UNLOCKED_TOOLS) - policy.names
            base.add("final_answer")  # safety invariant
        else:
            base = set(DEFAULT_UNLOCKED_TOOLS)

        self._base_unlocked = base
        self.unlocked_tools = set(base)

    async def shutdown(self) -> None:
        """Shutdown all MCP providers."""
        if not self._initialized:
            return
        if self._mcp_providers:
            await asyncio.gather(*(p.shutdown() for p in self._mcp_providers))
        self._initialized = False

    def unlock_tool(self, name: str) -> None:
        if name not in self.unlocked_tools:
            self._unlock_events.append(name)
        self.unlocked_tools.add(name)

    def drain_unlock_events(self) -> list[str]:
        """Return tools unlocked since the last drain, clearing the buffer."""
        events, self._unlock_events = self._unlock_events, []
        return events

    def clear_discovered_tools(self) -> None:
        """Reset the discovered tools set for a new agent turn by reverting to the
        workspace-policy-adjusted base set (not raw DEFAULT_UNLOCKED_TOOLS)."""
        self.unlocked_tools = set(self._base_unlocked)
        self._unlock_events.clear()

    def get_litellm_tools(self) -> list[dict]:
        def _clean_schema(schema: Any, is_root: bool = False, defs: dict | None = None) -> Any:
            if not isinstance(schema, dict):
                return schema
            if is_root:
                defs = schema.get("$defs", {})
            cleaned = {}
            for k, v in schema.items():
                if k in ("title", "default", "$defs"):
                    continue
                if is_root and k == "type" and v == "object":
                    continue
                if k == "$ref" and isinstance(v, str) and defs:
                    ref_name = v.split("/")[-1]
                    if ref_name in defs:
                        return _clean_schema(defs[ref_name], is_root=False, defs=defs)
                if k == "anyOf" and isinstance(v, list):
                    non_null = [t for t in v if isinstance(t, dict) and t.get("type") != "null"]
                    if len(non_null) == 1:
                        cleaned.update(_clean_schema(non_null[0], is_root=False, defs=defs))
                        continue
                if isinstance(v, dict):
                    cleaned[k] = _clean_schema(v, is_root=False, defs=defs)
                elif isinstance(v, list):
                    cleaned[k] = [_clean_schema(i, is_root=False, defs=defs) if isinstance(i, dict) else i for i in v]
                else:
                    cleaned[k] = v
            return cleaned

        all_tools = []
        # 1. Native tools
        for name, t in self._native_tools.items():
            if name in self.unlocked_tools:
                all_tools.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": _clean_schema(t.parameters, is_root=True),
                    },
                })

        # 2. MCP tools
        for provider in self._mcp_providers:
            for t in provider.list_tools():
                if t.name in self.unlocked_tools:
                    all_tools.append({
                        "type": "function",
                        "function": {
                            "name": t.name,
                            "description": t.description or "",
                            "parameters": _clean_schema(t.parameters, is_root=True),
                        },
                    })

        return all_tools

    async def dispatch(self, name: str, raw_args: dict | str) -> str:
        """Dispatch a tool invocation.

        Checks native tools in O(1) time first, then falls back to MCP providers.
        """
        if isinstance(raw_args, str):
            import json

            try:
                raw_args = json.loads(raw_args) if raw_args else {}
            except json.JSONDecodeError as e:
                return f"[TOOL ERROR] Invalid JSON arguments: {e}"
        if not isinstance(raw_args, dict):
            raw_args = {}

        # 1. O(1) lookup for native tools
        if name in self._native_tools:
            try:
                return await self.call_tool(name, raw_args)
            except Exception as e:
                return f"[ERROR] Execution failed: {e}"

        # 2. Fall back to MCP providers
        for provider in self._mcp_providers:
            if name in provider.tool_names:
                try:
                    return await provider.execute(name, raw_args)
                except Exception as e:
                    return f"[ERROR] Execution failed: {e}"

        return f"[ERROR] Unknown tool: {name}"

    def discover_builtin_tools(self) -> None:
        discover_builtin_tools()


# Historical aliases for decorator and singleton access
CitrineToolBox = ToolRegistry
registry = ToolRegistry("Citrine Core Tools")
toolbox = registry


def discover_builtin_tools() -> None:
    """Dynamically imports everything in src/tools/builtin/"""
    import importlib
    import pkgutil
    import src.tools.builtin

    for _, module_name, _ in pkgutil.iter_modules(getattr(src.tools.builtin, "__path__", [])):
        importlib.import_module(f"src.tools.builtin.{module_name}")


# Module-level singleton: exactly one workspace context per process.
# Module globals are visible from worker threads (unlike ContextVars),
# so no propagation is needed in main.py's @work(thread=True) worker.
_executor: ToolExecutor | None = None


def get_executor() -> ToolExecutor:
    if _executor is None:
        raise RuntimeError("ToolExecutor not initialized")
    return _executor


# ---------------------------------------------------------------------------
# ToolExecutor — file-system context
# ---------------------------------------------------------------------------


class ToolExecutor:
    """Workspace-confined file-system context. Passed to tools as ``context``."""

    def __init__(self, workspace_root: str | Path, install_dir: str | Path):
        self.workspace_root = Path(workspace_root).resolve()
        self.install_dir = Path(install_dir).resolve()
        self.session_id: str | None = None

        self.ast_manager = ASTManager(self.workspace_root)

        global _executor
        _executor = self

    def bind_session(self, session_id: str) -> None:
        """Single mutation point for session_id.

        All callers that need to (re)point this executor at a session —
        `main.py` (mount / home reset) and `SessionMixin.load_session` —
        go through this method instead of assigning `session_id` directly,
        so `grep bind_session` is a complete inventory of who changes
        session state.

        Per-turn output folder routing (tool_results_dir) is handled
        directly in agent_loop.execute_turn, which sets self.output_folder
        after bootstrap_turn returns the turn directory.
        """
        self.session_id = session_id

    def get_path_hint(self, path: str) -> str:
        """Generate a hint when a path looks like it has a redundant prefix."""
        if "/" not in path or path.startswith("."):
            return ""
        first_segment = path.split("/", 1)[0]
        rest = path.split("/", 1)[1]
        try:
            first_resolved = (self.workspace_root / first_segment).resolve()
            if not first_resolved.exists():
                return f" Hint: paths are relative to the workspace root. Try '{rest}' instead of '{path}'."
        except Exception:
            pass
        return ""

    def resolve_existing(self, rel_path: str) -> Path:
        """Resolve a path and ensure it exists."""
        resolved = self._resolve_path(rel_path)
        if not resolved.exists():
            hint = self.get_path_hint(rel_path)
            raise FileNotFoundError(f"[ERROR] Path not found: {rel_path}.{hint}")
        return resolved

    def resolve_file(self, rel_path: str) -> Path:
        """Resolve a path and ensure it is a file."""
        resolved = self._resolve_path(rel_path)
        if not resolved.is_file():
            hint = self.get_path_hint(rel_path)
            raise FileNotFoundError(f"[ERROR] File not found: {rel_path}.{hint}")
        return resolved

    def resolve_directory(self, rel_path: str) -> Path:
        """Resolve a path and ensure it is a directory."""
        resolved = self._resolve_path(rel_path)
        if not resolved.is_dir():
            hint = self.get_path_hint(rel_path)
            raise FileNotFoundError(f"[ERROR] Directory not found: {rel_path}.{hint}")
        return resolved

    def _resolve_path(self, rel_path: str) -> Path:
        if not rel_path:
            raise ValueError("Path argument must not be empty.")

        # 1. Strip bash-escaped spaces (common LLM hallucination)
        rel_path = rel_path.replace(r"\ ", " ")

        # 2. Fix stray spaces around directory separators (e.g. "Folder / File.md")
        rel_path = rel_path.replace(" / ", "/")

        try:
            p = Path(rel_path)
            # 3. If it's an absolute path inside the workspace, make it relative
            if p.is_absolute() and p.is_relative_to(self.workspace_root):
                rel_path = str(p.relative_to(self.workspace_root))
        except ValueError:
            pass

        # 4. If the agent redundantly included the workspace folder name at the start
        workspace_name = self.workspace_root.name
        if rel_path.startswith(f"{workspace_name}/"):
            rel_path = rel_path[len(workspace_name) + 1:]

        resolved = (self.workspace_root / rel_path).resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise ValueError(
                f"Path traversal denied: '{rel_path}' resolves outside workspace root."
            )

        # Protect critical system files from agent tampering
        try:
            rel_to_workspace = resolved.relative_to(self.workspace_root)
            parts = rel_to_workspace.parts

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
