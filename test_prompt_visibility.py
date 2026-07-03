import sys
from pathlib import Path

# Add project root to path
root = Path(__file__).resolve().parent
sys.path.append(str(root))

from src.kernel.prompt_builder import PromptBuilder
from src.tools.tool_executor import registry


def main():
    pb = PromptBuilder()
    workspace_root = root
    install_dir = root  # Assuming install dir is also root for this test
    session_id = "test_session_123"

    print("=== MASTER INDEX PROMPT ===")
    prompt = pb.build_master_index_prompt(
        workspace_root=workspace_root,
        install_dir=install_dir,
        required_context=[],
        session_id=session_id,
    )

    # Let's add the live scratchpad system notice like agent_loop.py does
    prompt += (
        "\n\n<system_notice>\n"
        f"You have a live scratchpad at `.citrine/sessions/{session_id}/scratchpad.md`. "
        "Use the `update_scratchpad` tool to update this scratchpad "
        "as a running list of 'Things I am currently working on this hour'.\n"
        "</system_notice>"
    )

    print(prompt)
    print("\n=== END MASTER INDEX PROMPT ===")

    print("\n=== SYSTEM INJECTION IN USER MESSAGE ===")
    user_goal = """
I want to see everything Citrine sees
"""

    print("User Message:", user_goal)

    # Simulating semantic memory injection
    mock_semantic_results = "Mock semantic memory result: 'test_prompt_visibility.py is a script to print out prompts.'"
    print("\nInjected User Message:")
    injected = (
        user_goal
        + f"\n\n<semantic_memory_injection>\n{mock_semantic_results}\n</semantic_memory_injection>\n"
    )
    print(injected)

    print("\n=== TOOL SCHEMA (What the agent sees for tools) ===")
    from src.tools.tool_executor import discover_builtin_tools

    discover_builtin_tools()

    # Print the available tools
    tools = registry.get_litellm_tools()
    print(f"Number of available tools: {len(tools)}")
    if tools:
        import json

        for tool in tools:
            print(f"\nTool Schema: {tool.get('function', {}).get('name')}")
            print(json.dumps(tool, indent=2))


if __name__ == "__main__":
    main()
