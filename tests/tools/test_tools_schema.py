# Citrine v0.5.0
# tests/test_tools_schema.py
import json

from src.tools.tool_executor import discover_builtin_tools, registry, toolbox


def test_litellm_tools_schema():
    # Load all builtin tools
    discover_builtin_tools()
    
    # Let's unlock all tools that the proxy natively knows about to simulate what the LLM sees
    # The _LegacyRegistryProxy has a set of `unlocked_tools`. Let's just unlock them all.
    for tool in toolbox.list_tools():
        registry.unlock_tool(tool.name)
        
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
    for tool in toolbox.list_tools():
        registry.unlock_tool(tool.name)
    
    litellm_tools = registry.get_litellm_tools()
    
    for tool in litellm_tools:
        func = tool["function"]
        assert func["description"].strip() != "", f"Tool {func['name']} is missing a description."
        
        # Checking if properties exist in parameters
        params = func["parameters"]
        assert "properties" in params, f"Tool {func['name']} is missing parameter properties."
        # If the tool has no inputs, properties might be empty, but should exist.


import pytest


@pytest.mark.asyncio
async def test_registry_dispatch_dict_and_string_arguments():
    """Verify registry.dispatch accepts both pre-parsed dict and backwards-compatible JSON string."""
    discover_builtin_tools()

    # Tool call with dict args
    res_dict = await registry.dispatch("get_env", {"key": "NONEXISTENT_VAR_12345"})
    assert isinstance(res_dict, str)

    # Tool call with JSON string args
    res_str = await registry.dispatch("get_env", json.dumps({"key": "NONEXISTENT_VAR_12345"}))
    assert isinstance(res_str, str)
    assert res_dict == res_str

    # Malformed JSON string returns tool error
    res_err = await registry.dispatch("get_env", "{invalid-json")
    assert "[TOOL ERROR]" in res_err

