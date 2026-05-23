# Citrine v0.0.5
# src/agents/history.py
# Version: 1
# Purpose: Context hygiene, token-aware trimming, and history management.

from typing import Any, Optional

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
    tool_idxs = [i for i, m in enumerate(messages) if m.get("role") == "tool" and i < last_assistant_idx]
            
    for i in tool_idxs:
        messages[i]["content"] = "<system_notice>Result cleared to save context space. If you critically need this exact data again, you must re-run the tool.</system_notice>"
        messages[i].pop("_tokens", None)
        
        # Check if we've saved enough tokens
        total_tokens = sum(estimate_tokens(m) for m in messages)
        if total_tokens <= safe_token_threshold:
            break

def trim_request_messages(request_messages: list[dict], max_tokens: int) -> None:
    """Rolling in-place token-aware trim of the request_messages payload."""

    total_tokens = sum(estimate_tokens(m) for m in request_messages)
    if total_tokens <= max_tokens:
        return

    # If we are over budget, we don't just trim 1 message. 
    # We trim aggressively to create "headroom" so the cache doesn't break again next turn.
    target_budget = max_tokens - 1500 # Free up 1500 tokens of headroom
    
    system_msgs = [m for m in request_messages if m.get("role") == "system"]
    non_system_msgs = [m for m in request_messages if m.get("role") != "system"]

    latest_user_msg = next((m for m in reversed(non_system_msgs) if m.get("role") == "user"), None)

    budget = target_budget - sum(estimate_tokens(m) for m in system_msgs)
    if latest_user_msg:
        budget -= estimate_tokens(latest_user_msg)

    keep = []
    for msg in reversed(non_system_msgs):
        if msg is latest_user_msg:
            keep.insert(0, msg)
            continue

        cost = estimate_tokens(msg)
        if budget - cost > 0:
            keep.insert(0, msg)
            budget -= cost
        else:
            if latest_user_msg and latest_user_msg not in keep:
                keep.insert(0, latest_user_msg)
            break

    request_messages.clear()
    request_messages.extend(system_msgs + keep)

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
