# Citrine
# src/tools/builtin/dispatch_ops.py
# Purpose: Meta-tool dispatcher providing unified dynamic tool execution
#          while preserving static KV cache invariance for LiteLLM.

import json
from typing import Annotated, Any

from pydantic import BeforeValidator, Field

from src.tools.registry import toolbox


def _coerce_tool_arguments(value: Any) -> dict[str, Any]:
    """Normalize None, empty strings, or JSON-encoded objects into a dict."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return {}
        try:
            parsed = json.loads(stripped)
        except (json.JSONDecodeError, TypeError) as e:
            raise ValueError(f"Invalid JSON in tool arguments: {e}") from e
        if parsed is None:
            return {}
        if isinstance(parsed, dict):
            return parsed
        raise ValueError(
            f"Tool arguments JSON must decode to an object, got {type(parsed).__name__}."
        )
    raise ValueError(
        f"Tool arguments must be a dict or JSON object string, got {type(value).__name__}."
    )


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
        BeforeValidator(_coerce_tool_arguments),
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

    try:
        normalized_args = _coerce_tool_arguments(arguments)
    except ValueError as e:
        return f"[TOOL ERROR] {e}"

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

    return await registry.dispatch(name, normalized_args)
