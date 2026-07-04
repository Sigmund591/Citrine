# Citrine v0.1.0
# src/tools/mcp_client.py
# Version: 2
# Purpose: MCP Client managing server lifecycle + schemas mapping.
#          Supports both stdio (legacy) and SSE (HTTP/TCP) transports.

import os
import sys
import json
import signal
import logging
import asyncio
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Set, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client

from src.core import config as citrine_config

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
    """Manages the lifecycle of the MCP server subprocess and client connection.
    
    Supports two transport modes (controlled via config.yaml `mcp.transport`):
      - "stdio" (default): Classic subprocess pipes via StdioServerParameters.
      - "sse": HTTP/SSE over TCP. The server can be managed (spawned by Citrine)
               or unmanaged (an externally running server).
    """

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

        # Managed subprocess handle (only used in SSE managed mode)
        self._server_process: Optional[subprocess.Popen] = None

        # Transport config (read from config.yaml)
        self._transport: str = citrine_config.get("mcp.transport", "stdio")
        self._managed: bool = citrine_config.get("mcp.managed", True)
        self._server_url: str = citrine_config.get("mcp.server_url", "http://127.0.0.1")
        self._port: int = int(citrine_config.get("mcp.port", 8000))
        self._connect_timeout: int = int(citrine_config.get("mcp.connect_timeout", 10))
        self._max_retries: int = int(citrine_config.get("mcp.max_retries", 5))

        # Server tools cache: { name: { "name": str, "description": str, "inputSchema": dict } }
        self.server_tools: Dict[str, Dict[str, Any]] = {}

        # Set of tools discovered by the agent during the current turn/session
        self.discovered_tools: Set[str] = set()
        self.locked_tools: Set[str] = set()

    @property
    def sse_url(self) -> str:
        """Build the full SSE endpoint URL from config."""
        base = self._server_url.rstrip("/")
        return f"{base}:{self._port}/sse"

    async def start(self) -> None:
        """Start the MCP server subprocess and connect the client session."""
        logger.info("Starting MCP Client (transport=%s)...", self._transport)
        self._started_event.clear()
        self._stop_event.clear()

        if self._transport == "sse":
            self._loop_task = asyncio.create_task(self._run_sse_client_loop())
        else:
            self._loop_task = asyncio.create_task(self._run_stdio_client_loop())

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

        # Terminate managed SSE subprocess
        self._terminate_managed_server()

        logger.info("MCP Client session stopped.")

    def _terminate_managed_server(self) -> None:
        """Send SIGTERM to the managed server subprocess, if one is running."""
        proc = self._server_process
        if proc is None:
            return
        try:
            if proc.poll() is None:
                logger.info("Sending SIGTERM to managed MCP server (pid=%d)", proc.pid)
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    logger.warning("Managed MCP server did not exit in 5s, sending SIGKILL")
                    proc.kill()
                    proc.wait(timeout=3)
        except Exception as e:
            logger.warning("Failed to terminate managed MCP server: %s", e)
        finally:
            self._server_process = None

    # ------------------------------------------------------------------
    # stdio transport (legacy, unchanged behavior)
    # ------------------------------------------------------------------

    async def _run_stdio_client_loop(self) -> None:
        """Background task: stdio transport — identical to the original implementation."""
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
                    await self._populate_tools_cache()
                    logger.info(
                        "MCP Client session started (stdio). Discovered %d tools.",
                        len(self.server_tools),
                    )
                    self._started_event.set()
                    await self._stop_event.wait()
        except Exception as e:
            logger.error("Error in MCP stdio client loop: %s", e)
            self._started_event.set()
        finally:
            self.session = None

    # ------------------------------------------------------------------
    # SSE transport (new)
    # ------------------------------------------------------------------

    def _spawn_managed_server(self) -> None:
        """Spawn the MCP server as a subprocess in SSE mode."""
        env = os.environ.copy()
        env.update({
            "CITRINE_WORKSPACE_ROOT": str(self.workspace_root),
            "CITRINE_MCP_TRANSPORT": "sse",
            "CITRINE_MCP_PORT": str(self._port),
            "CITRINE_MCP_HOST": "127.0.0.1",
            "PYTHONPATH": str(self.install_dir),
        })
        if self.session_id:
            env["CITRINE_SESSION_ID"] = self.session_id

        cmd = [sys.executable, "-m", "src.tools.mcp_server"]
        logger.info("Spawning managed MCP SSE server: %s (port=%d)", " ".join(cmd), self._port)

        self._server_process = subprocess.Popen(
            cmd,
            cwd=str(self.install_dir),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    async def _wait_for_server(self) -> bool:
        """Wait for the SSE server to accept connections using exponential backoff.
        
        Returns True if the server became available, False if all retries exhausted.
        """
        import httpx

        url = self.sse_url.replace("/sse", "/")  # Health check against base
        delay = 0.5
        for attempt in range(1, self._max_retries + 1):
            # Check that the managed subprocess hasn't crashed
            if self._managed and self._server_process is not None:
                if self._server_process.poll() is not None:
                    logger.error(
                        "Managed MCP server exited prematurely (returncode=%s)",
                        self._server_process.returncode,
                    )
                    return False

            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    resp = await client.get(url)
                    # Any HTTP response means the server is up (even 404 is fine)
                    logger.info(
                        "MCP SSE server is up (attempt %d, status=%d)", attempt, resp.status_code
                    )
                    return True
            except (httpx.ConnectError, httpx.TimeoutException, OSError):
                logger.debug(
                    "SSE server not ready (attempt %d/%d), retrying in %.1fs",
                    attempt, self._max_retries, delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._connect_timeout)

        logger.error("SSE server did not become available after %d retries", self._max_retries)
        return False

    async def _run_sse_client_loop(self) -> None:
        """Background task: SSE transport — connects to the MCP server over HTTP/SSE."""
        # Step 1: Optionally spawn the managed server subprocess
        if self._managed:
            self._spawn_managed_server()
            server_ready = await self._wait_for_server()
            if not server_ready:
                logger.error("Failed to start managed MCP SSE server")
                self._started_event.set()
                return

        # Step 2: Connect via the MCP SDK's sse_client
        url = self.sse_url
        logger.info("Connecting to MCP SSE endpoint: %s", url)

        try:
            async with sse_client(url, timeout=float(self._connect_timeout)) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.session = session
                    await self._populate_tools_cache()
                    logger.info(
                        "MCP Client session started (SSE). Discovered %d tools.",
                        len(self.server_tools),
                    )
                    self._started_event.set()
                    await self._stop_event.wait()
        except Exception as e:
            logger.error("Error in MCP SSE client loop: %s", e)
            self._started_event.set()
        finally:
            self.session = None

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    async def _populate_tools_cache(self) -> None:
        """Fetch the tool list from the connected session and populate the local cache."""
        if self.session is None:
            return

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
            # Surface SSE-specific connection errors clearly
            error_msg = str(e)
            if any(keyword in error_msg.lower() for keyword in ("closed", "disconnect", "connection", "eof", "broken pipe")):
                return f"[TOOL ERROR] MCP connection lost during '{name}' execution: {error_msg}. The SSE transport may have dropped."
            return f"[TOOL ERROR] Execution of '{name}' failed: {e}"
