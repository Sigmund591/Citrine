# Citrine v0.0.5
# src/tools/mcp_client.py
# Version: 1
# Purpose: MCP Client managing subprocess server lifecycle, schemas mapping,
#          and Progressive Discovery via the search_tools meta-tool.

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

class MCPClientManager:
    """Manages the lifecycle of the MCP server subprocess and client connection."""
    def __init__(self, workspace_root: Path, session_id: Optional[str] = None):
        self.workspace_root = workspace_root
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
            "PYTHONPATH": str(self.workspace_root),
        }
        if self.session_id:
            env["CITRINE_SESSION_ID"] = self.session_id

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "src.tools.mcp_server"],
            env=env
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
                        self.server_tools[name] = {
                            "name": name,
                            "description": desc,
                            "inputSchema": schema
                        }
                        
                    logger.info(f"MCP Client session started. Discovered {len(self.server_tools)} tools on server.")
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
        """Reset the discovered tools set for a new agent turn."""
        self.discovered_tools.clear()

    def unlock_tool(self, name: str):
        if name in self.locked_tools:
            self.locked_tools.remove(name)
            self.discovered_tools.add(name)

    def get_litellm_tools(self) -> List[Dict[str, Any]]:
        """
        Return the schemas for the search_tools meta-tool, plus any tools
        discovered during the current run.
        """
        search_tools_schema = {
            "type": "function",
            "function": {
                "name": "search_tools",
                "description": (
                    "Discover available tools by topic/keyword (e.g. 'read file', 'grep', 'git'). "
                    "You MUST use this meta-tool to search for and unlock tools before you can invoke them."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Topic or keyword matching the needed tool (e.g. 'read', 'directory', 'git')"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
        
        tools = [search_tools_schema]
        
        # 2. Inject Built-in Always-On Primitives
        always_on = ["recall_past_session", "search_skills"]
        for t_name in always_on:
            if t_name in self.server_tools:
                t = self.server_tools[t_name]
                tools.append({
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["inputSchema"]
                    }
                })

        for name in self.discovered_tools:
            if name not in always_on and name in self.server_tools and name not in self.locked_tools:
                t = self.server_tools[name]
                tools.append({
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["inputSchema"]
                    }
                })
        return tools

    async def dispatch(self, name: str, raw_args: Any) -> str:
        """
        Dispatch a tool call. Run search_tools client-side,
        otherwise delegate execution to the MCP Server.
        """
        if name == "search_tools":
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args) if raw_args else {}
                except Exception:
                    args = {}
            else:
                args = raw_args
            query = args.get("query", "")
            return self.search_tools(query)
            
        if name in self.locked_tools:
            return f"[TOOL ERROR] Tool '{name}' is physically locked by the security matrix. You MUST use 'read_file' to read its corresponding SKILL.md playbook before the environment will allow you to execute it."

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
                t_type = getattr(item, "type", "") or (item.get("type") if isinstance(item, dict) else "")
                if t_type == "text":
                    text_text = getattr(item, "text", "") or (item.get("text", "") if isinstance(item, dict) else "")
                    text_contents.append(text_text)
                    
            return "\n".join(text_contents)
            
        except Exception as e:
            return f"[TOOL ERROR] Execution of '{name}' failed: {e}"

    def search_tools(self, query: str) -> str:
        """Search available server tools by query, register matches, and return descriptions."""
        query_words = query.lower().split()
        if not query_words:
            return "Please provide a non-empty query for search_tools."
            
        matched_tools = []
        for name, t in self.server_tools.items():
            content = f"{name} {t['description']}".lower()
            if all(w in content for w in query_words):
                matched_tools.append(t)
                self.discovered_tools.add(name)
                
        if not matched_tools:
            return f"No tools found matching query: '{query}'."
            
        lines = [f"=== TOOLS DISCOVERED FOR QUERY: '{query}' ==="]
        for t in matched_tools:
            lines.append(f"\nTool: {t['name']}")
            lines.append(f"Description: {t['description']}")
            # Format parameters nicely for the LLM
            lines.append(f"Parameters schema: {json.dumps(t['inputSchema'])}")
            
        lines.append("\nThese tools are now unlocked and available for you to call in your next step. You can use them directly.")
        return "\n".join(lines)
