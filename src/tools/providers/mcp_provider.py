# Citrine v0.5.0
# src/tools/providers/mcp_provider.py
# Purpose: Dynamic provider that loads tools from an external MCP server via stdio.

import asyncio
from dataclasses import dataclass
import logging
from typing import Any

from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession

logger = logging.getLogger(__name__)


@dataclass
class MCPToolDef:
    name: str
    description: str
    parameters: dict[str, Any]


class MCPProvider:
    """Provides tools by connecting to an MCP server over stdio."""

    def __init__(self, name: str, command: str, args: list[str]):
        self.provider_name = name
        self.command = command
        self.args = args
        self._tools: list[MCPToolDef] = []
        self.session: ClientSession | None = None

        self._stop_event = asyncio.Event()
        self._ready_event = asyncio.Event()
        self._task: asyncio.Task | None = None

    @property
    def tool_names(self) -> set[str]:
        """Return the set of tool names provided by this server."""
        return {t.name for t in self._tools}

    async def initialize(self) -> None:
        """Connect to the MCP server and fetch its tools."""
        self._task = asyncio.create_task(self._run_server())
        try:
            await asyncio.wait_for(self._ready_event.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            logger.error(f"[ERROR] MCPProvider '{self.provider_name}' initialization timed out after 30s")

    async def _run_server(self) -> None:
        try:
            server_params = StdioServerParameters(command=self.command, args=self.args)
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.session = session

                    # Fetch tools
                    tools_response = await session.list_tools()
                    for t in tools_response.tools:
                        self._tools.append(
                            MCPToolDef(
                                name=t.name,
                                description=t.description or "",
                                parameters=t.inputSchema,
                            )
                        )
                    self._ready_event.set()

                    # Wait for shutdown signal
                    await self._stop_event.wait()
        except Exception as e:
            logger.error(f"[ERROR] MCPProvider '{self.provider_name}' failed: {e}")
            self._ready_event.set()

    async def shutdown(self) -> None:
        """Close the MCP session and subprocess."""
        self._stop_event.set()
        if self._task:
            try:
                await self._task
            except Exception as e:
                logger.error(f"[ERROR] MCPProvider '{self.provider_name}' failed to shutdown cleanly: {e}")

    def list_tools(self) -> list[MCPToolDef]:
        """Return the cached tools from the MCP server."""
        return self._tools

    async def execute(self, name: str, args: dict) -> str:
        """Call the tool on the MCP server."""
        if not self.session:
            return f"[ERROR] MCP server '{self.provider_name}' is not connected."

        try:
            result = await self.session.call_tool(name, arguments=args)
            output = []
            for content in result.content:
                if content.type == "text":
                    output.append(content.text)
                else:
                    output.append(f"[Non-text content: {content.type}]")

            if result.isError:
                return "[MCP ERROR] " + "\n".join(output)
            return "\n".join(output)

        except (BrokenPipeError, ConnectionError) as e:
            return f"[ERROR] MCP server '{self.provider_name}' has disconnected. Try restarting it: {e}"
        except Exception as e:
            return f"[ERROR] Execution failed on MCP server '{self.provider_name}': {e}"
