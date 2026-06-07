# Citrine v0.0.9
# src/tools/mcp_server.py
# Version: 1
# Purpose: Decoupled MCP Server wrapping all legacy workspace tools via FastMCP.

import os
import sys
import logging
from pathlib import Path
from typing import Any, Callable, cast

# Ensure workspace root is in path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.tools.tool_executor import ToolExecutor, registry
from mcp.server.fastmcp import FastMCP

# Load workspace root
workspace_root_env = os.environ.get("CITRINE_WORKSPACE_ROOT")
if workspace_root_env:
    workspace_root = Path(workspace_root_env).resolve()
else:
    workspace_root = Path.cwd().resolve()

# Configure logger to write to file instead of stderr to prevent TUI corruption
log_dir = workspace_root / ".citrine" / "logs"
try:
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(log_dir / "mcp_server.log")]
except Exception:
    handlers = [logging.NullHandler()]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=handlers
)
logger = logging.getLogger("mcp_server")

logger.info(f"MCP Server starting with workspace root: {workspace_root}")

# Initialize workspace context
install_dir = Path(__file__).resolve().parents[2]
executor = ToolExecutor(workspace_root, install_dir)
session_id_env = os.environ.get("CITRINE_SESSION_ID")
if session_id_env:
    executor.session_id = os.environ.get("CITRINE_SESSION_ID", "default_session")
    executor.session_dir = executor.workspace_root / ".citrine" / "sessions" / session_id_env  # type: ignore
registry.context = executor
registry.discover_builtin_tools()

mcp = FastMCP("Citrine Core Tools")

def build_tool_wrapper(tool_name: str) -> Callable:
    """Compile a wrapper function matching the tool's Pydantic schema for FastMCP to introspect."""
    tool_obj = registry.tools[tool_name]
    schema_cls = tool_obj.schema
    fields = schema_cls.model_fields
    
    params_parts = []
    args_parts = []
    
    for f_name, f_info in fields.items():
        annotation = f_info.annotation
        type_str = "Any"
        if annotation is str:
            type_str = "str"
        elif annotation is int:
            type_str = "int"
        elif annotation is float:
            type_str = "float"
        elif annotation is bool:
            type_str = "bool"
        elif getattr(annotation, "__origin__", None) is list or annotation is list:
            type_str = "list"
        elif getattr(annotation, "__origin__", None) is dict or annotation is dict:
            type_str = "dict"
            
        if not f_info.is_required():
            default_val = f_info.default
            if default_val is None:
                params_parts.append(f"{f_name}: {type_str} = None")
            elif isinstance(default_val, str):
                params_parts.append(f"{f_name}: {type_str} = {repr(default_val)}")
            else:
                params_parts.append(f"{f_name}: {type_str} = {default_val}")
        else:
            params_parts.append(f"{f_name}: {type_str}")
            
        args_parts.append(f"{repr(f_name)}: {f_name}")
        
    params_str = ", ".join(params_parts)
    args_str = ", ".join(args_parts)
    cleaned_doc = tool_obj.description.replace('"""', '\\"\\"\\"')
    if tool_obj.is_locked:
        cleaned_doc = "[LOCKED] " + cleaned_doc
    
    fn_code = f"""
async def {tool_name}({params_str}) -> str:
    \"\"\"{cleaned_doc}\"\"\"
    return await registry.dispatch({repr(tool_name)}, {{{args_str}}})
"""
    local_vars: dict[str, Any] = {"registry": registry, "Any": Any}
    exec(fn_code, globals(), local_vars)
    return cast(Callable, local_vars[tool_name])

# Wrap and register all tools in registry
for name in sorted(registry.tools.keys()):
    try:
        wrapper_fn = build_tool_wrapper(name)
        mcp.add_tool(wrapper_fn)
        logger.info(f"Registered tool {name}")
    except Exception as e:
        logger.error(f"Failed to register tool {name}: {e}")

if __name__ == "__main__":
    mcp.run()
