# Citrine
# src/tools/registry.py
# Purpose: Single source of truth for tool schemas and dispatch. `registry.get_litellm_tools()`
#          emits baseline tools + `call_tool`; dispatch emits canonical `ToolExecutionResult`.
#          Dynamic tools execute strictly via `call_tool`.

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from pydantic import create_model

from src.core.workspace_manifest import ToolPolicy
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS

if TYPE_CHECKING:
    from src.tools.providers.mcp_provider import MCPProvider


# ---------------------------------------------------------------------------
# Tool definition + Registry
# ---------------------------------------------------------------------------


def _freeze_schema(value: Any) -> Any:
    """Freeze shared native schemas; emitted request schemas remain fresh copies."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_schema(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_schema(v) for v in value)
    return value


@dataclass(frozen=True)
class _ToolDef:
    """An immutable registered callable, argument model, and schema."""

    name: str
    description: str
    fn: Callable
    args_model: Any  # pydantic model class built from the function signature
    parameters: Mapping[str, Any] | None = None

    def __post_init__(self):
        schema = self.parameters
        if schema is None:
            schema = self.args_model.model_json_schema()
        object.__setattr__(self, "parameters", _freeze_schema(schema))


_active_registry: ContextVar[ToolRegistry | None] = ContextVar("active_tool_registry", default=None)


def get_registry() -> ToolRegistry:
    """Return the task/thread-scoped registry, or the global TUI registry."""
    scoped = _active_registry.get()
    return registry if scoped is None else scoped


@contextmanager
def registry_scope(active: ToolRegistry) -> Generator[None]:
    """Bind an entire session turn, independently of executor session_scope.

    asyncio.to_thread propagates this context automatically. Raw executor/thread
    callers must explicitly propagate contextvars.copy_context().
    """
    token = _active_registry.set(active)
    try:
        yield
    finally:
        _active_registry.reset(token)


class ToolRegistry:
    """In-process tool registry managing native tools and optional MCP providers.

    Native tools are first-class and registered via `@toolbox.tool(...)` (or `@registry.tool(...)`).
    Dispatches native tools in O(1) time and falls back to MCP servers when unmatched.
    """

    def __init__(self, title: str = "Citrine Core Tools"):
        self.title = title
        self._native_tools: dict[str, _ToolDef] = {}
        self._mcp_providers: list[MCPProvider] = []
        self._owner = self
        self._initialized = False

        # _base_unlocked is the effective starting set after applying workspace
        # tool policy. It is computed once in initialize() and used by
        # clear_discovered_tools() to reset between turns.
        self._tool_policy: ToolPolicy = ToolPolicy()
        self._base_unlocked: set[str] = set(DEFAULT_UNLOCKED_TOOLS)
        # Mutable per-session copy: unlock_tool() adds to this at runtime.
        self.unlocked_tools: set[str] = set(DEFAULT_UNLOCKED_TOOLS)
        # Tools manually disabled by the user or policy.
        self.disabled_tools: set[str] = set()
        # Skills manually disabled by the user or policy.
        self.disabled_skills: set[str] = set()
        # Skills loaded or unlocked in the active session.
        self.discovered_skills: set[str] = set()
        # Tools unlocked out-of-band (e.g. via UI skill toggles or /skill command)
        # that persist across turn replays until clear_discovered_tools() is called directly.
        self._pinned_unlocked_tools: set[str] = set()
        # Newly unlocked tool names since the last drain_unlock_events() call.
        self._unlock_events: list[str] = []

    # ── Session views ─────────────────────────────────────────────────
    # fork_session() returns a lightweight view sharing immutable definitions
    # and provider lifecycle with the owner, while owning independent mutable
    # capability state (unlocks, toggles, unlock events). Views are created
    # per web session; the TUI keeps using the global registry directly.

    @property
    def is_session_view(self) -> bool:
        return self._owner is not self

    def fork_session(self) -> ToolRegistry:
        """Create a per-session view of this registry.

        Shares native tool definitions and MCP providers (single initialize /
        shutdown lifecycle on the owner), but copies mutable capability state so
        concurrent sessions cannot observe each other's unlocks or toggles.
        """
        if self.is_session_view:
            raise RuntimeError("Cannot fork a session view; fork the owner registry.")
        view = ToolRegistry.__new__(ToolRegistry)
        view.title = self.title
        view._native_tools = self._native_tools
        view._mcp_providers = self._mcp_providers
        view._owner = self
        view._initialized = False
        view._tool_policy = self._tool_policy
        view._base_unlocked = set(self._base_unlocked)
        view.unlocked_tools = set(self._base_unlocked)
        view.disabled_tools = set(self.disabled_tools)
        view.disabled_skills = set(self.disabled_skills)
        view.discovered_skills = set(self.discovered_skills)
        view._pinned_unlocked_tools = set(self._pinned_unlocked_tools)
        view._unlock_events = []
        return view

    def tool(self, name: str, description: str = ""):
        """Decorator: register a (sync or async) function as a native tool."""
        if self.is_session_view:
            raise RuntimeError("Tool registration is owned by the root registry.")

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
        with registry_scope(self):
            result = tool.fn(**kwargs)
            if inspect.isawaitable(result):
                result = await result
            return str(result)

    def _is_policy_allowed(self, name: str) -> bool:
        """Return True if the active workspace ToolPolicy allows `name`."""
        if name == "final_answer":
            return True
        policy = getattr(self, "_tool_policy", None)
        if policy is None:
            return True
        if policy.mode == "deny":
            return name not in policy.names
        if policy.mode == "allow":
            return name in policy.names
        return True

    def _discovered_mcp_tool_names(self) -> set[str]:
        """Collect concrete tool names from initialized MCP providers."""
        names: set[str] = set()
        for provider in self._mcp_providers:
            raw_names = getattr(provider, "tool_names", None)
            if isinstance(raw_names, (set, frozenset, list, tuple)):
                names.update(raw_names)
        return names

    def register_mcp_provider(self, provider: MCPProvider) -> None:
        """Register an external MCP tool provider on the lifecycle owner only."""
        if self.is_session_view:
            raise RuntimeError("Provider registration belongs to the owner registry.")
        self._mcp_providers.append(provider)
        raw_names = getattr(provider, "tool_names", None)
        if isinstance(raw_names, (set, frozenset, list, tuple)):
            for t_name in raw_names:
                if self._is_policy_allowed(t_name):
                    self._base_unlocked.add(t_name)
                    self.unlocked_tools.add(t_name)

    async def initialize(self, workspace_root: Path | None = None) -> None:
        """Initialize providers on the owner before forking; views never own I/O."""
        if self.is_session_view or self._initialized:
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
            self.apply_tool_policy(self._tool_policy)
        self._initialized = True

    def apply_tool_policy(self, policy: ToolPolicy) -> None:
        """Apply a workspace tool policy to narrow the default unlocked set.

        Called during initialize() and preserved across unlock_tool() / dispatch().
        final_answer is always included as a safety invariant.
        """
        self._tool_policy = policy
        mcp_tools = self._discovered_mcp_tool_names()
        if policy.mode == "allow":
            base = set(policy.names) | {"final_answer"}
        elif policy.mode == "deny":
            base = ((set(DEFAULT_UNLOCKED_TOOLS) | mcp_tools) - set(policy.names)) | {"final_answer"}
        else:
            base = set(DEFAULT_UNLOCKED_TOOLS) | mcp_tools

        self._base_unlocked = base
        self.unlocked_tools = set(base)
        self._pinned_unlocked_tools = {
            t for t in self._pinned_unlocked_tools if self._is_policy_allowed(t)
        }

    async def shutdown(self) -> None:
        """Only the owner shuts down shared providers, after all sessions stop."""
        if self.is_session_view or not self._initialized:
            return
        if self._mcp_providers:
            await asyncio.gather(*(p.shutdown() for p in self._mcp_providers))
        self._initialized = False

    def unlock_tool(self, name: str) -> None:
        if not self._is_policy_allowed(name):
            return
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
        self.discovered_skills.clear()
        self._pinned_unlocked_tools.clear()
        self._unlock_events.clear()

    def disable_tool(self, name: str) -> None:
        """Disable a tool from being passed to the model (final_answer cannot be disabled)."""
        if name == "final_answer":
            return
        self.disabled_tools.add(name)

    def enable_tool(self, name: str) -> None:
        """Re-enable a previously disabled tool."""
        self.disabled_tools.discard(name)

    def set_tool_state(self, name: str, enabled: bool) -> None:
        """Enable or disable a specific tool."""
        if enabled:
            self.enable_tool(name)
        else:
            self.disable_tool(name)

    def enable_all_tools(self) -> None:
        """Re-enable all tools."""
        self.disabled_tools.clear()

    def disable_all_tools(self) -> None:
        """Disable all unlocked tools except final_answer."""
        all_unlocked = set(self.unlocked_tools) | set(self._base_unlocked) | self._discovered_mcp_tool_names()
        self.disabled_tools = {t for t in all_unlocked if t != "final_answer"}

    def disable_skill(self, name: str) -> None:
        """Disable a skill from being used or loaded."""
        self.disabled_skills.add(name)
        self.discovered_skills.discard(name)

    def enable_skill(self, name: str) -> None:
        """Re-enable a previously disabled skill."""
        self.disabled_skills.discard(name)

    def set_skill_state(self, name: str, enabled: bool) -> None:
        """Enable or disable a specific skill."""
        if enabled:
            self.enable_skill(name)
        else:
            self.disable_skill(name)

    def enable_all_skills(self) -> None:
        """Re-enable all skills."""
        self.disabled_skills.clear()

    def disable_all_skills(self, all_skills: list[str] | None = None) -> None:
        """Disable all skills."""
        if all_skills:
            self.disabled_skills = set(all_skills)
        self.discovered_skills.clear()

    def get_litellm_tools(self) -> list[dict]:
        def _clean_schema(schema: Any, is_root: bool = False, defs: Mapping | None = None) -> Any:
            if not isinstance(schema, Mapping):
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
                if k == "anyOf" and isinstance(v, (list, tuple)):
                    non_null = [t for t in v if isinstance(t, Mapping) and t.get("type") != "null"]
                    if len(non_null) == 1:
                        cleaned.update(_clean_schema(non_null[0], is_root=False, defs=defs))
                        continue
                if k == "properties" and isinstance(v, Mapping):
                    # Keys inside "properties" are tool parameter names (e.g. "title", "default"),
                    # not JSON-Schema metadata keywords — preserve every parameter key.
                    cleaned[k] = {
                        prop_name: _clean_schema(prop_schema, is_root=False, defs=defs)
                        if isinstance(prop_schema, Mapping)
                        else prop_schema
                        for prop_name, prop_schema in v.items()
                    }
                elif isinstance(v, Mapping):
                    cleaned[k] = _clean_schema(v, is_root=False, defs=defs)
                elif isinstance(v, (list, tuple)):
                    cleaned[k] = [_clean_schema(i, is_root=False, defs=defs) if isinstance(i, Mapping) else i for i in v]
                else:
                    cleaned[k] = v
            return cleaned

        # Base tools only — locked to self._base_unlocked to preserve the <tools>
        # KV cache prefix across all turns and skill loads. Skill-unlocked tools
        # are executed via the `call_tool` meta-tool rather than mutating this schema array.
        base_allowed = (self._base_unlocked - self.disabled_tools) | {"final_answer"}
        all_tools = []

        # 1. Native tools — emit base tools only
        for name, t in self._native_tools.items():
            if name in base_allowed:
                all_tools.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": _clean_schema(t.parameters, is_root=True),
                    },
                })

        # 2. MCP tools — external tools included only if in base_allowed
        for provider in self._mcp_providers:
            all_tools.extend(
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": _clean_schema(t.parameters, is_root=True),
                    },
                }
                for t in provider.list_tools()
                if t.name in base_allowed
            )

        return all_tools

    async def dispatch(self, name: str, args: dict | None = None) -> str:
        """Dispatch a tool invocation.

        Checks native tools in O(1) time first, then falls back to MCP providers.
        Expects `args` as an already-parsed dict (deserialized once in
        `tool_parser.sanitize_json_arguments`).

        Tools that are registered but not yet unlocked (locked behind a skill
        load) are rejected with an informative error directing the model to
        load the relevant skill first.
        """
        if not isinstance(args, dict):
            args = {}

        if not self._is_policy_allowed(name):
            return f"[TOOL ERROR] '{name}' is blocked by workspace tool policy."

        # Guard: reject calls to tools that are registered but not yet unlocked.
        # The tool schema includes all native tools for KV cache stability,
        # but execution is gated here until the relevant skill is loaded.
        active_tools = (self.unlocked_tools - self.disabled_tools) | {"final_answer"}
        if name in self._native_tools and name not in active_tools:
            return (
                f"[TOOL ERROR] '{name}' is not yet available. "
                f"Load the skill that provides this tool first using load_skill."
            )

        # 1. O(1) lookup for native tools
        if name in self._native_tools:
            try:
                return await self.call_tool(name, args)
            except Exception as e:
                return f"[ERROR] Execution failed: {e}"

        # 2. Fall back to MCP providers
        for provider in self._mcp_providers:
            if name in provider.tool_names:
                if name in self.disabled_tools:
                    return f"[TOOL ERROR] '{name}' is currently disabled."
                if name not in active_tools:
                    return (
                        f"[TOOL ERROR] '{name}' is not yet available. "
                        f"Load the skill that provides this tool first using load_skill."
                    )
                try:
                    with registry_scope(self):
                        return await provider.execute(name, args)
                except Exception as e:
                    return f"[ERROR] Execution failed: {e}"

        return f"[ERROR] Unknown tool: {name}"

    def is_mcp_tool(self, name: str) -> bool:
        """Return True if the specified tool name is provided by any registered MCP provider."""
        return any(name in provider.tool_names for provider in self._mcp_providers)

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
