# Citrine v0.0.5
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
    
    manager = MCPClientManager(workspace)
    try:
        await manager.start()
        
        # Verify tools are populated from server
        assert len(manager.server_tools) > 0
        assert "read_file" in manager.server_tools
        assert "list_dir" in manager.server_tools
        assert manager.tools == manager.server_tools
        
        # Verify search_tools and always-on primitives are returned by default
        initial_tools = manager.get_litellm_tools()
        assert len(initial_tools) == 3
        tool_names = {t["function"]["name"] for t in initial_tools}
        assert "search_tools" in tool_names
        assert "update_scratchpad" in tool_names
        assert "recall_past_session" in tool_names
        
    finally:
        await manager.stop()

@pytest.mark.asyncio
async def test_mcp_client_progressive_discovery(tmp_path):
    workspace = tmp_path
    manager = MCPClientManager(workspace)
    try:
        await manager.start()
        
        # Verify search_tools functionality
        search_res = manager.search_tools("read")
        assert "read_file" in search_res
        assert "read_file" in manager.discovered_tools
        
        # Now get_litellm_tools should include read_file and any other matched tools
        unlocked_tools = manager.get_litellm_tools()
        assert len(unlocked_tools) > 1
        tool_names = {t["function"]["name"] for t in unlocked_tools}
        assert "search_tools" in tool_names
        assert "read_file" in tool_names
        
    finally:
        await manager.stop()

@pytest.mark.asyncio
async def test_mcp_client_dispatch(tmp_path):
    # Create a test file to read
    workspace = tmp_path
    test_file = workspace / "hello.txt"
    test_file.write_text("Hello, MCP!", encoding="utf-8")
    
    manager = MCPClientManager(workspace)
    try:
        await manager.start()
        
        # Dispatch search_tools client-side
        search_res = await manager.dispatch("search_tools", {"query": "read"})
        assert "read_file" in search_res
        
        # Dispatch read_file to the server
        read_res = await manager.dispatch("read_file", {"path": str(test_file)})
        assert "Hello, MCP!" in read_res
        
    finally:
        await manager.stop()
