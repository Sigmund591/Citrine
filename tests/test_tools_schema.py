# Citrine v0.1.5
# tests/test_tools_schema.py
# Version: 1
import json
import pytest
from src.tools.tool_executor import registry, discover_builtin_tools

def test_litellm_tools_schema():
    # Load all builtin tools
    discover_builtin_tools()
    
    # Let's unlock all tools that the proxy natively knows about to simulate what the LLM sees
    # The _LegacyRegistryProxy has a set of `unlocked_tools`. Let's just unlock them all.
    for tool_name in list(registry.unlocked_tools):
        registry.unlock_tool(tool_name)
        
    litellm_tools = registry.get_litellm_tools()
    
    assert isinstance(litellm_tools, list)
    assert len(litellm_tools) > 0, "No tools were returned for LiteLLM."
    
    # Dump to a file for manual inspection as requested by the user
    # "i want to see what citrine sees tool arrays everything"
    # Sorted by name so the dump is deterministic — otherwise it reorders on
    # every run (registration order varies with imports) and churns the diff.
    with open("tests/tool_arrays_dump.json", "w") as f:
        json.dump(
            sorted(litellm_tools, key=lambda t: t["function"]["name"]), f, indent=2
        )
        
    # Check that each tool has the required structure
    for tool in litellm_tools:
        assert tool["type"] == "function"
        assert "name" in tool["function"]
        assert "description" in tool["function"]
        assert "parameters" in tool["function"]

def test_tool_friction_points():
    """
    Looking for friction points:
    Friction point 1: If descriptions are missing, LLMs will hallucinate or fail.
    Friction point 2: If parameters lack schemas, tools fail validation.
    """
    discover_builtin_tools()
    for tool_name in list(registry.unlocked_tools):
        registry.unlock_tool(tool_name)
    
    litellm_tools = registry.get_litellm_tools()
    
    for tool in litellm_tools:
        func = tool["function"]
        assert func["description"].strip() != "", f"Tool {func['name']} is missing a description."
        
        # Checking if properties exist in parameters
        params = func["parameters"]
        assert "properties" in params, f"Tool {func['name']} is missing parameter properties."
        # If the tool has no inputs, properties might be empty, but should exist.
