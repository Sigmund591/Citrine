# Citrine
# tests/test_tools_schema.py
import json

from src.tools.registry import discover_builtin_tools, registry, toolbox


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
async def test_registry_dispatch_dict_arguments():
    """Verify registry.dispatch accepts pre-parsed dict arguments."""
    discover_builtin_tools()
    registry.unlock_tool("get_env")

    # Tool call with dict args
    res_dict = await registry.dispatch("get_env", {})
    assert isinstance(res_dict, str)
    assert len(res_dict) > 0


def test_clean_schema_preserves_title_and_default_parameter_names():
    """_clean_schema must strip JSON-Schema metadata without deleting tool parameters named title or default."""
    from src.tools.registry import ToolRegistry

    reg = ToolRegistry("SchemaParamTest")

    @reg.tool(name="create_card", description="Create a card with title and default flag.")
    def create_card(title: str, default: str = "no", body: str = "") -> str:
        return f"{title}:{default}:{body}"

    reg._base_unlocked.add("create_card")
    tools = reg.get_litellm_tools()
    card_def = next(t for t in tools if t["function"]["name"] == "create_card")
    params = card_def["function"]["parameters"]
    props = params["properties"]
    required = params.get("required", [])

    assert "title" in props
    assert "default" in props
    assert "body" in props
    assert props["title"]["type"] == "string"
    assert "title" not in props["title"]
    assert "default" not in props["default"]
    assert set(required).issubset(props.keys())


