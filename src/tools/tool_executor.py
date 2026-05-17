# Citrine v0.0.1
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
    CONFIG_PATH = Path(os.getenv("CITRINE_CONFIG_PATH", "config.yaml"))
    with open(CONFIG_PATH, "r") as f:
        config = yaml.safe_load(f)
except Exception:
    config = {"output_cap": int(os.getenv("CITRINE_OUTPUT_CAP", "8000"))}

_OUTPUT_CAP = config.get("output_cap", int(os.getenv("CITRINE_OUTPUT_CAP", "8000")))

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

    def to_xml_schema(self) -> str:
        schema = self.schema.model_json_schema()
        xml = [f'<tool name="{self.name}">']
        xml.append(f'  <description>{self.description}</description>')
        if "properties" in schema and schema["properties"]:
            xml.append('  <parameters>')
            required = set(schema.get("required", []))
            for param_name, param_details in schema["properties"].items():
                req_str = "true" if param_name in required else "false"
                param_type = param_details.get("type", "string")
                desc = param_details.get("description", "")
                xml.append(f'    <parameter name="{param_name}" type="{param_type}" required="{req_str}">')
                if desc:
                    xml.append(f'      <description>{desc}</description>')
                xml.append('    </parameter>')
            xml.append('  </parameters>')
        xml.append('</tool>')
        return "\n".join(xml)

    def execute(self, raw_args: dict | str) -> str:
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
            result = self.fn(**kwargs)
            return str(result) if result is not None else ""
        except Exception as e:
            return f"[TOOL ERROR] Execution of '{self.name}' failed: {type(e).__name__}: {e}"

class ToolRegistry:
    def __init__(self):
        self.tools: Dict[str, Tool] = {}
        self.context: "ToolExecutor | None" = None

    def register(self, name: str, description: str, schema: Type[BaseModel]):
        def decorator(fn: Callable):
            self.tools[name] = Tool(name, description, schema, fn)
            return fn
        return decorator

    def get_schemas(self) -> List[str]:
        return [t.to_xml_schema() for t in self.tools.values()]

    def get_litellm_tools(self) -> List[dict]:
        return [t.to_litellm() for t in self.tools.values()]

    def dispatch(self, name: str, raw_args: dict | str) -> str:
        if name not in self.tools:
            return f"[TOOL ERROR] Unknown tool '{name}'. Available: {sorted(self.tools)}"
        return self.tools[name].execute(raw_args)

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

    def __init__(self, workspace_root: "str | Path", kernel=None):
        self.workspace_root = Path(workspace_root).resolve()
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
        return resolved

    def _cap(self, text: str) -> str:
        from src.core.llm_utils import truncate_output
        return truncate_output(text, max_chars=_OUTPUT_CAP)
