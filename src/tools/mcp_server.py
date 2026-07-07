# Citrine v0.1.5
# src/tools/mcp_server.py
# Version: 1
# Purpose: Decoupled MCP Server wrapping all legacy workspace tools via FastMCP.

import os
import sys
import logging
from pathlib import Path

# Ensure workspace root is in path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.tools.tool_executor import ToolExecutor, mcp, discover_builtin_tools
from src.tools.tool_allowlist import DEFAULT_UNLOCKED_TOOLS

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
    handlers=handlers,
    force=True,
)
logger = logging.getLogger("mcp_server")

logger.info(f"MCP Server starting with workspace root: {workspace_root}")

# Initialize workspace context
install_dir = Path(__file__).resolve().parents[2]
executor = ToolExecutor(workspace_root, install_dir)
session_id_env = os.environ.get("CITRINE_SESSION_ID")
if session_id_env:
    executor.session_id = os.environ.get("CITRINE_SESSION_ID", "default_session")
    executor.session_dir = (
        executor.workspace_root / ".citrine" / "sessions" / session_id_env
    )  # type: ignore

# This imports all the tools and registers them with the `@mcp.tool()` decorators
discover_builtin_tools()

for name, tool in mcp._tool_manager._tools.items():
    if name not in DEFAULT_UNLOCKED_TOOLS:
        if tool.description and not tool.description.startswith("[LOCKED] "):
            tool.description = "[LOCKED] " + tool.description

if __name__ == "__main__":
    # Determine transport mode: config.yaml → default "stdio"
    from src.core import config as _citrine_config
    transport = _citrine_config.get("mcp.transport", "stdio").lower()

    if transport == "sse":
        port = int(_citrine_config.get("mcp.port", 8000))
        host_url = _citrine_config.get("mcp.server_url", "http://127.0.0.1")
        # Extract host IP from URL (e.g., http://127.0.0.1 -> 127.0.0.1)
        host = host_url.split("://")[-1].split(":")[0].split("/")[0]
        logger.info(f"MCP Server starting in SSE mode on {host}:{port}")
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.run(transport="sse")
    else:
        logger.info("MCP Server starting in stdio mode")
        mcp.run()

