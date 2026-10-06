# Citrine
# src/tools/builtin/plan_ops.py
# Purpose: Built-in tool for writing the session-scoped plan.md.
# Primary: plan.

import asyncio
from typing import Annotated

from pydantic import Field

from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor


@toolbox.tool(
    name="plan",
    description=(
        "Structure your approach BEFORE acting on multi-step tasks (3+ edits, or "
        "research-then-act). Writes to plan.md which persists across turns. Use instead of "
        "narrating plans in prose (prose plans get truncated)."
    ),
)
async def plan(
    content: Annotated[
        str,
        Field(description="The full markdown content to write into the plan."),
    ],
) -> str:
    def _blocking_io():
        try:
            if not hasattr(get_executor(), "workspace_root"):
                return "[ERROR] Tool execution environment is missing workspace_root."

            session_dir = get_executor().get_session_dir()
            if session_dir is None:
                return "[ERROR] Tool execution environment is missing session_id."

            plan_path = session_dir / "plan.md"
            plan_path.parent.mkdir(parents=True, exist_ok=True)

            plan_path.write_text(content, encoding="utf-8")
            return "[SYSTEM SUCCESS] Successfully updated plan."
        except Exception as e:
            return f"[ERROR] Could not update plan: {e}"

    return await asyncio.to_thread(_blocking_io)
