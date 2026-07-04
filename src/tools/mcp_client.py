# Citrine v0.1.0
# src/tools/mcp_client.py
# Version: 1
# Purpose: MCP Client managing subprocess server lifecycle, schemas mapping,

import os
import sys
import json
import logging
import asyncio
from pathlib import Path
from typing import Dict, Any, List, Set, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logger = logging.getLogger("mcp_client")


def _clean_schema(schema: Any, is_root: bool = False) -> Any:
    """Recursively clean up auto-generated JSON schema bloat for LLM consumption."""
    if not isinstance(schema, dict):
        return schema
    
    cleaned = {}
    for k, v in schema.items():
        if k in ("title", "default"):
            continue
        if is_root and k == "type" and v == "object":
            # The user explicitly requested stripping "type": "object" at the root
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


class MCPClientManager:
    """Manages the lifecycle of the MCP server subprocess and client connection."""

    def __init__(
        self, workspace_root: Path, install_dir: Path, session_id: Optional[str] = None
    ):
        self.workspace_root = workspace_root
        self.install_dir = install_dir
        self.session_id = session_id
        self.session: Optional[ClientSession] = None
        self._loop_task: Optional[asyncio.Task] = None
        self._started_event = asyncio.Event()
        self._stop_event = asyncio.Event()

        # Server tools cache: { name: { "name": str, "description": str, "inputSchema": dict } }
        self.server_tools: Dict[str, Dict[str, Any]] = {}

        # Set of tools discovered by the agent during the current turn/session
        self.discovered_tools: Set[str] = set()
        self.locked_tools: Set[str] = set()

    async def start(self) -> None:
        """Start the MCP server subprocess and connect the client session."""
        logger.info("Starting MCP Server subprocess...")
        self._started_event.clear()
        self._stop_event.clear()
        self._loop_task = asyncio.create_task(self._run_client_loop())
        await self._started_event.wait()

    async def stop(self) -> None:
        """Gracefully shut down the client and the server subprocess."""
        logger.info("Stopping MCP Client session...")
        self._stop_event.set()
        if self._loop_task:
            try:
                await self._loop_task
            except Exception as e:
                logger.warning(f"Error in client loop execution: {e}")
            self._loop_task = None
        logger.info("MCP Client session stopped.")

    async def _run_client_loop(self) -> None:
        """Background task running the context managers in the same asyncio task context."""
        env = {
            "CITRINE_WORKSPACE_ROOT": str(self.workspace_root),
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(self.install_dir),
        }
        if self.session_id:
            env["CITRINE_SESSION_ID"] = self.session_id

        server_params = StdioServerParameters(
            command=sys.executable, args=["-m", "src.tools.mcp_server"], env=env
        )
        try:
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.session = session

                    # Populate the server tools cache
                    tools_result = await self.session.list_tools()
                    self.server_tools = {}
                    for t in getattr(tools_result, "tools", []):
                        name = getattr(t, "name", "")
                        desc = getattr(t, "description", "")
                        schema = getattr(t, "inputSchema", {})
                        if desc.startswith("[LOCKED] "):
                            self.locked_tools.add(name)
                            desc = desc.replace("[LOCKED] ", "", 1)
                        schema = _clean_schema(schema, is_root=True)
                        self.server_tools[name] = {
                            "name": name,
                            "description": desc,
                            "inputSchema": schema,
                        }

                    logger.info(
                        f"MCP Client session started. Discovered {len(self.server_tools)} tools on server."
                    )
                    self._started_event.set()

                    # Keep active until stop() is called
                    await self._stop_event.wait()
        except Exception as e:
            logger.error(f"Error in MCP client connection loop: {e}")
            # Ensure start() doesn't hang if startup fails
            self._started_event.set()
        finally:
            self.session = None

    @property
    def tools(self) -> Dict[str, Any]:
        """Expose server_tools for backward-compatibility with UI widgets (e.g. banner)."""
        return self.server_tools

    def clear_discovered_tools(self) -> None:
        """Reset the discovered tools set for a new agent turn by re-locking them."""
        for name in self.discovered_tools:
            self.locked_tools.add(name)
        self.discovered_tools.clear()

    def unlock_tool(self, name: str):
        if name in self.locked_tools:
            self.locked_tools.remove(name)
            self.discovered_tools.add(name)

    def get_litellm_tools(self) -> List[Dict[str, Any]]:
        """
        Return the schemas for all available (unlocked) tools.
        """
        tools = []
        for name, t in self.server_tools.items():
            if name not in self.locked_tools:
                tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": t["name"],
                            "description": t["description"],
                            "parameters": t["inputSchema"],
                        },
                    }
                )
        return tools

    async def dispatch(self, name: str, raw_args: Any) -> str:
        """
        Dispatch a tool call to the MCP Server.
        """

        if name in self.locked_tools:
            return f"[TOOL ERROR] Tool '{name}' is physically locked by the security matrix. You MUST use 'load_skill' to read its playbook before the environment will allow you to execute it."

        if name not in self.server_tools:
            return f"[TOOL ERROR] Unknown tool '{name}'."

        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args else {}
            except Exception as e:
                return f"[TOOL ERROR] Invalid arguments JSON: {e}"
        else:
            args = raw_args

        try:
            if not self.session:
                return "[TOOL ERROR] MCP Client Session is not connected."

            result = await self.session.call_tool(name, arguments=args)

            # Combine text content from the result Content objects
            text_contents = []
            for item in getattr(result, "content", []):
                t_type = getattr(item, "type", "") or (
                    item.get("type") if isinstance(item, dict) else ""
                )
                if t_type == "text":
                    text_text = getattr(item, "text", "") or (
                        item.get("text", "") if isinstance(item, dict) else ""
                    )
                    text_contents.append(text_text)

            return "\n".join(text_contents)

        except Exception as e:
            return f"[TOOL ERROR] Execution of '{name}' failed: {e}"
