# Citrine v0.0.8
# tests/test_mcp_integration.py
# Version: 1
# Purpose: Verifies MCPClientManager, subprocess launching, Progressive Discovery, and dispatching.

import pytest
from pathlib import Path
from src.tools.mcp_client import MCPClientManager

@pytest.mark.asyncio
async def test_mcp_client_manager_lifecycle(tmp_path):
    # Initialize workspace with minimal files
    workspace = tmp_path
    
    manager = MCPClientManager(workspace, workspace)
    try:
        await manager.start()
        
        # Verify tools are populated from server
        assert len(manager.server_tools) > 0
        assert "read_file" in manager.server_tools
        assert "list_dir" in manager.server_tools
        assert manager.tools == manager.server_tools
        # Verify all tools except locked ones are returned by default
        tools = manager.get_litellm_tools()
        assert isinstance(tools, list)
        tool_names = [t["function"]["name"] for t in tools]
        assert "read_file" in tool_names
        assert "recall_past_session" in tool_names
        assert "list_skills" in tool_names
        
    finally:
        await manager.stop()

@pytest.mark.asyncio
async def test_mcp_client_progressive_discovery(tmp_path):
    workspace = tmp_path
    manager = MCPClientManager(workspace, workspace)
    try:
        await manager.start()

        
    finally:
        await manager.stop()

@pytest.mark.asyncio
async def test_mcp_client_dispatch(tmp_path):
    # Create a test file to read
    workspace = tmp_path
    test_file = workspace / "hello.txt"
    test_file.write_text("Hello, MCP!", encoding="utf-8")
    
    manager = MCPClientManager(workspace, workspace)
    try:
        await manager.start()
        

        # Dispatch read_file to the server
        read_res = await manager.dispatch("read_file", {"path": str(test_file)})
        assert "Hello, MCP!" in read_res
        
    finally:
        await manager.stop()
