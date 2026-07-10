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
import re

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


def manage_context_budget(messages: list[dict], context_window: int) -> None:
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
    """
    budget = max(4000, context_window - 1500)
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

    # Pre-compute token estimate once upon insertion
    entry["_tokens"] = _estimate_tokens_str(content) + 50
    chat_history.append(entry)


def get_compressible_slice(
    chat_history: list[dict[str, Any]],
    context_window: int,
    threshold_pct: float = 0.5,
    compress_pct: float = 0.7,
) -> tuple[int, int, str]:
    """
    Checks if chat_history exceeds threshold_pct of context_window.
    If so, returns the start and end indices of the slice to compress, and the raw text of that slice.
    Returns (-1, -1, "") if no compression is needed.
    """
    total_tokens = sum(estimate_tokens(m) for m in chat_history)
    threshold = int(context_window * threshold_pct)

    if total_tokens <= threshold:
        return -1, -1, ""

    target_tokens = int(total_tokens * compress_pct)

    start_idx = 0
    end_idx = 0
    accumulated = 0
    text_to_compress = ""

    for i in range(len(chat_history)):
        # Don't compress the very last message just in case
        if i == len(chat_history) - 1:
            break

        m = chat_history[i]
        cost = estimate_tokens(m)
        accumulated += cost
        end_idx = i

        role = m.get("role", "unknown")
        content = str(m.get("content", ""))

        # Strip semantic memory injections to prevent context summarizer hallucination
        content = re.sub(
            r"<semantic_memory_injection>.*?</semantic_memory_injection>",
            "",
            content,
            flags=re.DOTALL,
        )

        text_to_compress += f"[{role.upper()}]: {content.strip()}\n\n"

        if accumulated >= target_tokens:
            break

    if end_idx <= start_idx:
        return -1, -1, ""

    return start_idx, end_idx, text_to_compress


def apply_compression(
    chat_history: list[dict[str, Any]],
    start_idx: int,
    end_idx: int,
    summary: str,
    turn: int,
    timestamp: str,
) -> None:
    """
    Replaces the slice [start_idx, end_idx] with a single compressed notice.
    """
    compressed_msg = {
        "role": "user",
        "content": f"<compressed_history>\n{summary}\n</compressed_history>",
        "raw_content": summary,
        "timestamp": timestamp,
        "turn": turn,
    }
    compressed_msg["_tokens"] = _estimate_tokens_str(compressed_msg["content"]) + 50

    del chat_history[start_idx : end_idx + 1]
    chat_history.insert(start_idx, compressed_msg)
