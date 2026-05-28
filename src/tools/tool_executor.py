# Citrine v0.0.8
# src/tools/tool_executor.py
# Version: 1
# Purpose: Executes allowlisted file-system tools via a typed Pydantic registry.

import glob
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Type

from pydantic import BaseModel, Field, ValidationError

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
# Tool wrapper + Registry
# ---------------------------------------------------------------------------

class Tool:
    """A typed callable that auto-generates its LiteLLM schema from a Pydantic model."""

    def __init__(self, name: str, description: str, schema: type[BaseModel], fn: Callable):
        self.name = name
        self.description = description
        self.schema = schema
        self.fn = fn
        self._cached_schema: dict | None = None
        self.is_locked = False

    def to_litellm(self) -> dict:
        """Generate (and cache) the OpenAI/LiteLLM-compatible tool schema."""
        if self._cached_schema is None:
            self._cached_schema = {
                "type": "function",
                "function": {
                    "name": self.name,
                    "description": self.description,
                    "parameters": self.schema.model_json_schema(),
                },
            }
        return self._cached_schema



    async def execute(self, raw_args: dict | str) -> str:
        """Validate args via Pydantic; surface any failure as an observation, not an exception."""
        # 1. Parse JSON if needed
        try:
            if isinstance(raw_args, str):
                raw_args = json.loads(raw_args) if raw_args else {}
        except json.JSONDecodeError as e:
            return f"[TOOL ERROR] Invalid JSON arguments: {e}"

        if not isinstance(raw_args, dict):
            return f"[TOOL ERROR] Arguments must be an object, got {type(raw_args).__name__}."

        # 2. Validate against schema
        try:
            args = self.schema.model_validate(raw_args)
        except ValidationError as e:
            return f"[TOOL ERROR] Schema validation failed for '{self.name}':\n{e.json(indent=2)}"

        # 3. Execute; capture runtime errors (e.g., path traversal ValueError) as observations
        try:
            kwargs = args.model_dump()
            import inspect
            sig = inspect.signature(self.fn)
            if 'context' in sig.parameters:
                kwargs['context'] = registry.context
            
            # --- DRY PATH RESOLUTION ---
            if registry.context:
                for key in ["path", "old_path", "new_path", "directory"]:
                    if key in kwargs and isinstance(kwargs[key], str):
                        try:
                            kwargs[key] = registry.context._resolve_path(kwargs[key])
                        except ValueError as e:
                            return f"[ERROR] {e}"
            # ---------------------------

            if inspect.iscoroutinefunction(self.fn):
                result = await self.fn(**kwargs)
            else:
                result = self.fn(**kwargs)
            
            return str(result) if result is not None else ""
        except ValueError as e:
            return f"[ERROR] {e}"
        except Exception as e:
            return f"[TOOL ERROR] Execution of '{self.name}' failed: {type(e).__name__}: {e}"

class ToolRegistry:
    def __init__(self):
        self.tools: Dict[str, Tool] = {}
        self.context: "ToolExecutor | None" = None

    def register(self, name: str, description: str, schema: Type[BaseModel], locked: bool = False):
        def decorator(fn: Callable):
            tool = Tool(name, description, schema, fn)
            tool.is_locked = locked
            self.tools[name] = tool
            return fn
        return decorator

    def unlock_tool(self, name: str):
        if name in self.tools:
            self.tools[name].is_locked = False

    def get_litellm_tools(self) -> List[dict]:
        return [t.to_litellm() for t in self.tools.values() if not t.is_locked]

    async def dispatch(self, name: str, raw_args: dict | str) -> str:
        if name not in self.tools:
            return f"[TOOL ERROR] Unknown tool '{name}'. Available: {sorted(self.tools)}"
        return await self.tools[name].execute(raw_args)

    def discover_builtin_tools(self):
        """Dynamically imports everything in src/tools/builtin/"""
        import importlib
        import pkgutil
        import src.tools.builtin
        
        for _, module_name, _ in pkgutil.iter_modules(src.tools.builtin.__path__):
            importlib.import_module(f"src.tools.builtin.{module_name}")

# Create the global singleton
registry = ToolRegistry()

# ---------------------------------------------------------------------------
# ToolExecutor — file-system context (kept for legacy support / helpers)
# ---------------------------------------------------------------------------

class ToolExecutor:
    """
    Workspace-confined file-system context. Passed to tools as `context`.
    """

    def __init__(self, workspace_root: "str | Path", install_dir: "str | Path", kernel=None):
        self.workspace_root = Path(workspace_root).resolve()
        self.install_dir = Path(install_dir).resolve()
        self.session_id: str | None = None
        self.session_dir: Path | None = None
        
        self.ast_manager = ASTManager(self.workspace_root)
        from src.memory.semantic_search import SemanticSearchManager
        self.semantic_manager = SemanticSearchManager(self.workspace_root, kernel)
        registry.context = self

    def _resolve_path(self, rel_path: str) -> Path:
        if not rel_path:
            raise ValueError("Path argument must not be empty.")
        resolved = (self.workspace_root / rel_path).resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise ValueError(f"Path traversal denied: '{rel_path}' resolves outside workspace root.")
            
        # Protect critical system files from agent tampering
        try:
            rel_to_workspace = resolved.relative_to(self.workspace_root)
            parts = rel_to_workspace.parts
            
            # Block CITRINE.md at root (we don't want agents modifying project rules arbitrarily)
            if parts and len(parts) == 1 and parts[0] == "CITRINE.md":
                raise ValueError(f"Access denied: '{rel_path}' is a protected system file invisible to the agent.")
                
            # Block writes to the global installation if somehow they escape
            if resolved.is_relative_to(self.install_dir) and not resolved.is_relative_to(self.workspace_root):
                 raise ValueError(f"Access denied: Cannot modify Citrine installation files.")
        except ValueError as e:
            if "Access denied" in str(e):
                raise
                
        return resolved

