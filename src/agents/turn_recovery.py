# Citrine
# src/agents/turn_recovery.py
# Purpose: Generate recovery prompts and <system_notice> nudges for stuck turns.
# Owns: Nudge text generation, thought excerpt sanitization, budget exhaustion updates.
# Does NOT own: Loop execution, wire persistence, session log storage.

from __future__ import annotations

from typing import TYPE_CHECKING

from src.utils import llm_utils

if TYPE_CHECKING:
    from src.agents.turn_budget import TurnBudget


def build_stuck_recovery_messages(
    clean_text: str,
    thinking: str,
    budget_failure: bool,
    thought_failure: bool,
    budget: TurnBudget,
    max_thinking_chars: int = 8000,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Build assistant excerpt and targeted <system_notice> nudges for stuck turns."""
    is_pure_thought = not clean_text.strip()
    base_text = clean_text if not is_pure_thought else thinking

    if not base_text.strip():
        assistant_msg = {
            "role": "assistant",
            "content": "[No response content generated]",
        }
        user_msgs = [
            {
                "role": "system_notice",
                "content": (
                    "Your last turn produced NO response output or was truncated by context limits before completing. "
                    "If you have the information needed, call `final_answer` now to deliver your response. "
                    "If you still need information, call an appropriate tool with concise arguments."
                ),
            }
        ]
        return assistant_msg, user_msgs

    # Truncate internal thoughts to prevent context budget blowout
    excerpt = llm_utils.truncate_output(base_text, max_chars=max_thinking_chars)
    if is_pure_thought:
        excerpt = f"[Internal Thought Process — the user has NOT seen this]\n{excerpt}"

    assistant_msg = {"role": "assistant", "content": excerpt}
    user_msgs: list[dict[str, str]] = []

    if budget_failure:
        user_msgs.append(
            {
                "role": "system_notice",
                "content": (
                    "FAILED TO PROGRESS: ABSOLUTE TOOL BUDGET EXCEEDED. "
                    "Tools are now unavailable. Think carefully to finalize your reasoning, "
                    "and deliver your final response to the user NOW as plain text."
                ),
            }
        )
        budget.force_exhaust()
    elif thought_failure:
        user_msgs.append(
            {
                "role": "system_notice",
                "content": (
                    "Your last turn produced ONLY an internal thought process. The user "
                    "has seen none of it. If that thought already contains the answer "
                    "you composed, extract and deliver that exact answer to the user now "
                    "exclusively via the `final_answer` tool. Respond exclusively to the "
                    "user's CURRENT request. If you still need information, call an appropriate "
                    "tool to proceed."
                ),
            }
        )

    return assistant_msg, user_msgs
