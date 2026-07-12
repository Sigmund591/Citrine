# Citrine v0.1.5
# src/agents/history.py
# Version: 3
# Purpose: Context hygiene, token-aware trimming, and history management.
#
# Context Management Architecture
# ================================
# Three layers operate in sequence to prevent context window overflow:
#
#   Layer 1 (agent_loop.py): Truncates individual tool *results* before they
#     enter the message list. Fires proactively on every tool call.
#
#   Layer 2 (this file, manage_context_budget): Single-pass context budget
#     manager called at the start of each iteration. Two phases:
#       Phase 1 — "hollow" old tool results (preserves message structure).
#       Phase 2 — drop oldest messages if still over budget.
#     Replaces the former separate clear_old_tool_uses + trim_request_messages
#     functions to eliminate the litellm.utils dependency, the O(n²) re-count,
#     and the two-threshold confusion (they were only 500 tokens apart).

from typing import Any, Optional

from src.core.llm_utils import estimate_tokens as _estimate_tokens_str


def estimate_tokens(msg: dict) -> int:
    """Estimate token count for a message dict, caching in `_tokens`."""
    if "_tokens" in msg:
        return msg["_tokens"]
    content_str = str(msg.get("content", ""))
    overhead = 50 + (100 if "tool_calls" in msg else 0)
    tokens = _estimate_tokens_str(content_str) + overhead
    msg["_tokens"] = tokens
    return tokens


def manage_context_budget(
    messages: list[dict], context_window: int, reserve_tokens: int = 1500
) -> None:
    """Single-pass, in-place context window management.

    Replaces the former ``clear_old_tool_uses`` + ``trim_request_messages``
    pair.  Two phases:

    Phase 1 — Hollow out old tool results.
        Replace the *content* of tool messages that pre-date the most recent
        assistant message with a short stub.  This preserves the message
        skeleton (role, name, tool_call_id) so the LLM still knows the action
        was taken, while freeing the bulk of their tokens.

    Phase 2 — Drop oldest messages.
        If Phase 1 is not sufficient, remove messages from the front of the
        list, always keeping:
          • The system message (index 0, if present).
          • The first user message (the original task anchor).

    Args:
        messages:       The live request_messages list (mutated in-place).
        context_window: The model's total context window size in tokens.
        reserve_tokens: Headroom kept free for generation. For local backends
                        (Ollama num_ctx) the prompt and the completion share the
                        same window, so this should be the model's
                        max_output_tokens — a flat 1500 leaves a near-full
                        prompt with almost no room to generate.
    """
    budget = max(4000, context_window - max(1500, reserve_tokens))
    total = sum(estimate_tokens(m) for m in messages)
    if total <= budget:
        return

    # ── Phase 1: hollow old tool results ─────────────────────────────────────
    last_asst = max(
        (i for i, m in enumerate(messages) if m.get("role") == "assistant"),
        default=-1,
    )

    for i, m in enumerate(messages):
        if total <= budget:
            break
        if m.get("role") != "tool" or i >= last_asst:
            continue

        old_tokens = estimate_tokens(m)
        tool_name = m.get("name", "unknown")

        if tool_name == "load_skill":
            stub = (
                "<system_notice>Skill playbook was successfully loaded and tools were "
                "unlocked. The playbook text has been cleared to save space. "
                "You can still use the unlocked tools.</system_notice>"
            )
        else:
            stub = (
                "<system_notice>Result cleared to save context space. If you critically "
                "need this exact data again, you must re-run the tool.</system_notice>"
            )

        m["content"] = stub
        m.pop("_tokens", None)
        total -= old_tokens - estimate_tokens(m)

    if total <= budget:
        return

    # ── Phase 2: drop oldest messages ────────────────────────────────────────
    # Identify anchors to preserve.
    system_idx: int | None = None
    first_user_idx: int | None = None
    for i, m in enumerate(messages):
        role = m.get("role")
        if role == "system" and system_idx is None:
            system_idx = i
        if role == "user" and first_user_idx is None:
            first_user_idx = i
        if system_idx is not None and first_user_idx is not None:
            break

    pinned = {idx for idx in (system_idx, first_user_idx) if idx is not None}

    i = 0
    while total > budget and i < len(messages):
        if i not in pinned:
            removed = messages.pop(i)
            total -= estimate_tokens(removed)
            # Adjust pinned indices for removed element
            pinned = {p - 1 if p > i else p for p in pinned}
        else:
            i += 1


def append_history(
    chat_history: list[dict[str, Any]],
    role: str,
    content: str,
    raw_content: str,
    timestamp: str,
    turn: int,
    name: Optional[str] = None,
    tool_calls: Optional[list] = None,
    tool_call_id: Optional[str] = None,
    unlocked_tools: Optional[list[str]] = None,
) -> None:
    entry: dict[str, Any] = {
        "role": role,
        "content": content,
        "raw_content": raw_content,
        "timestamp": timestamp,
        "turn": turn,
    }
    if name:
        entry["name"] = name
    if tool_calls:
        entry["tool_calls"] = tool_calls
    if tool_call_id:
        entry["tool_call_id"] = tool_call_id
    if unlocked_tools:
        # Structured record of tools this call unlocked (load_skill). The
        # turn-start replay in execute_turn reads THIS field — never the
        # [UNLOCKED_TOOLS: ...] text marker, which is display-only and could
        # otherwise be forged by content that merely passes through a tool.
        entry["unlocked_tools"] = list(unlocked_tools)

    # Pre-compute token estimate once upon insertion
    entry["_tokens"] = _estimate_tokens_str(content) + 50
    chat_history.append(entry)
