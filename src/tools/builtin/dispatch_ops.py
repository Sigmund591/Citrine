# Citrine
# src/tools/builtin/dispatch_ops.py
# Purpose: Meta-tool dispatcher providing unified dynamic tool execution
#          while preserving static KV cache invariance for LiteLLM.

import json
from typing import Annotated, Any

from pydantic import Field

from src.tools.registry import toolbox


@toolbox.tool(
    name="call_tool",
    description=(
        "Execute an unlocked skill tool by name with the provided arguments dictionary. "
        "Use this for any tool unlocked via load_skill."
    ),
)
async def call_tool(
    name: Annotated[
        str,
        Field(
            description=(
                "The exact name of the unlocked tool to execute. Tool names are listed "
                "in the corresponding skill's SKILL.md under 'allowed-tools' and the "
                "'Tool Documentation' section — load the skill first to see its tools."
            )
        ),
    ],
    arguments: Annotated[
        dict[str, Any],
        Field(
            default_factory=dict,
            description="Key-value arguments matching the target tool's parameter specification.",
        ),
    ],
) -> str:
    """Execute an unlocked skill tool dynamically."""
    from src.tools.registry import get_registry

    registry = get_registry()

    # Prevent recursive call_tool loops
    if name == "call_tool":
        return "[TOOL ERROR] Cannot call 'call_tool' recursively."

    # Parse arguments if passed as a JSON string
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments else {}
        except (json.JSONDecodeError, TypeError) as e:
            return f"[TOOL ERROR] Invalid JSON in tool arguments: {e}"

    if not isinstance(arguments, dict):
        arguments = {}

    is_policy_allowed = getattr(registry, "_is_policy_allowed", None)
    if callable(is_policy_allowed) and is_policy_allowed(name) is False:
        return f"[TOOL ERROR] '{name}' is blocked by workspace tool policy."

    # Verify tool is unlocked and not disabled
    active_tools = (registry.unlocked_tools - registry.disabled_tools) | {"final_answer"}
    if name not in active_tools:
        return (
            f"[TOOL ERROR] '{name}' is not yet available. "
            f"Load the skill that provides this tool first using load_skill."
        )

    return await registry.dispatch(name, arguments)
