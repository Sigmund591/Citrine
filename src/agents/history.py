# Citrine v0.1.5
# src/agents/history.py
# Version: 1
# Purpose: Context hygiene, token-aware trimming, and history management.

from typing import Any, Optional
import re

import tiktoken


def estimate_tokens(msg: dict) -> int:
    if "_tokens" in msg:
        return msg["_tokens"]
    content_str = str(msg.get("content", ""))
    overhead = 50 + (100 if "tool_calls" in msg else 0)
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        tokens = len(enc.encode(content_str)) + overhead
    except Exception:
        tokens = (len(content_str) // 3) + overhead
    msg["_tokens"] = tokens
    return tokens


def clear_old_tool_uses(messages: list[dict], safe_token_threshold: int) -> None:
    """
    In-place: replace bloated tool-result content for the oldest tool messages
    ONLY if the total context exceeds `safe_token_threshold`.
    Preserves message structure (role, name) so the LLM still sees the action took place.
    """

    total_tokens = sum(estimate_tokens(m) for m in messages)
    if total_tokens <= safe_token_threshold:
        return

    # Find the index of the most recent "assistant" message
    last_assistant_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "assistant":
            last_assistant_idx = i
            break

    # Only clear tool messages that occurred BEFORE the most recent assistant message.
    # Tools that appear after the last assistant message are from the current batch
    # and MUST be preserved so the model can read their results on this iteration!
    tool_idxs = [
        i
        for i, m in enumerate(messages)
        if m.get("role") == "tool" and i < last_assistant_idx
    ]

    for i in tool_idxs:
        tool_name = messages[i].get("name", "unknown")
        if tool_name == "load_skill":
            messages[i]["content"] = (
                "<system_notice>Skill playbook was successfully loaded and tools were unlocked. The playbook text has been cleared to save space. You can still use the unlocked tools.</system_notice>"
            )
        else:
            messages[i]["content"] = (
                "<system_notice>Result cleared to save context space. If you critically need this exact data again, you must re-run the tool.</system_notice>"
            )
        messages[i].pop("_tokens", None)

        # Check if we've saved enough tokens
        total_tokens = sum(estimate_tokens(m) for m in messages)
        if total_tokens <= safe_token_threshold:
            break


from litellm.utils import trim_messages


def trim_request_messages(
    request_messages: list[dict], max_tokens: int, model: str = "gpt-4"
) -> None:
    """Rolling in-place token-aware trim of the request_messages payload using litellm."""

    total_tokens = sum(estimate_tokens(m) for m in request_messages)
    if total_tokens <= max_tokens:
        return

    # Free up 1500 tokens of headroom
    target_budget = max(max_tokens - 1500, int(max_tokens * 0.8))

    # Pin the first user message
    pinned_user_msg = None
    for m in request_messages:
        if m.get("role") == "user":
            pinned_user_msg = m
            break

    trimmed = trim_messages(
        messages=request_messages, model=model, max_tokens=target_budget
    )
    
    if pinned_user_msg and pinned_user_msg not in trimmed:
        if trimmed and trimmed[0].get("role") == "system":
            trimmed.insert(1, pinned_user_msg)
        else:
            trimmed.insert(0, pinned_user_msg)

    request_messages.clear()
    request_messages.extend(trimmed)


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
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        entry["_tokens"] = len(enc.encode(content)) + 50
    except Exception:
        entry["_tokens"] = (len(content) // 3) + 50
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
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        compressed_msg["_tokens"] = len(enc.encode(compressed_msg["content"])) + 50
    except Exception:
        compressed_msg["_tokens"] = (len(compressed_msg["content"]) // 3) + 50

    del chat_history[start_idx : end_idx + 1]
    chat_history.insert(start_idx, compressed_msg)
