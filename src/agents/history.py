# Citrine
# src/agents/history.py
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

from src.utils.llm_utils import estimate_tokens as _estimate_tokens_str


def estimate_tokens(msg: dict) -> int:
    """Estimate token count for a message dict, caching in `_tokens`."""
    if "_tokens" in msg:
        return msg["_tokens"]
    content_str = str(msg.get("content", ""))
    overhead = 50 + (100 if "tool_calls" in msg else 0)
    tokens = _estimate_tokens_str(content_str) + overhead
    msg["_tokens"] = tokens
    return tokens


def _build_hollow_stub(tool_name: str, content: str) -> str:
    """Build an informative stub from a tool result being hollowed.

    Extracts the first meaningful line and content size so the model
    retains awareness of what was cleared without re-running the tool.
    Cost: ~15-25 tokens vs thousands for the original content.
    """
    lines = content.splitlines()
    line_count = len(lines)

    # Extract first non-empty, non-XML-tag line as a preview
    preview = ""
    for line in lines[:10]:
        stripped = line.strip()
        if stripped and not stripped.startswith("<") and not stripped.startswith("["):
            preview = stripped[:120]
            break

    # Detect error signals in first ~500 chars
    head = content[:500].lower()
    had_error = any(kw in head for kw in ("error", "traceback", "exception", "failed", "fatal"))
    status = "Error" if had_error else "OK"

    parts = [f"[Cleared | {tool_name} | {line_count} lines | {status}"]
    if preview:
        parts.append(f' | "{preview}"')
    parts.append("]")
    return "".join(parts)


def _eviction_summary(msg: dict) -> str | None:
    """Extract a 1-line summary from a message being evicted in Phase 2.

    Returns None for tool messages (they're paired with their assistant
    and the assistant message carries the action description).
    """
    role = msg.get("role", "")
    content = str(msg.get("content", ""))

    if role == "tool":
        return None

    if role == "assistant":
        tool_calls = msg.get("tool_calls", [])
        if tool_calls:
            names = [tc.get("function", {}).get("name", "?") for tc in tool_calls if isinstance(tc, dict)]
            if names:
                return f"[Assistant called: {', '.join(names)}]"
        preview = content.strip().replace("\n", " ")[:80]
        return f'[Assistant: "{preview}"]' if preview else None

    if role == "user":
        preview = content.strip().replace("\n", " ")[:80]
        return f'[User: "{preview}"]' if preview else None

    return None


def _truncate_active_tool_content(msg: dict, target_tokens: int) -> None:
    """Truncate an active tool message's content in-place to fit within target_tokens."""
    content = str(msg.get("content", ""))
    has_wrapper = content.startswith("<tool_result>\n") and content.endswith("\n</tool_result>")
    inner = content[14:-15] if has_wrapper else content
    marker = "\n...[TRUNCATED to fit context window]...\n"
    if len(inner) <= len(marker) + 40:
        return

    char_budget = min(len(inner) - len(marker), max(40, (target_tokens - 55) * 3))
    for _ in range(12):
        head_len = max(20, int(char_budget * 0.7))
        tail_len = max(10, char_budget - head_len)
        truncated = f"{inner[:head_len]}{marker}{inner[-tail_len:]}"
        msg["content"] = f"<tool_result>\n{truncated}\n</tool_result>" if has_wrapper else truncated
        msg.pop("_tokens", None)
        if estimate_tokens(msg) <= target_tokens or char_budget <= 40:
            break
        char_budget = max(40, int(char_budget * 0.7))


def manage_context_budget(
    messages: list[dict], context_window: int, reserve_tokens: int = 1500
) -> list[str]:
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

    Returns:
        A list of 1-line eviction summaries for messages dropped in Phase 2.

    Args:
        messages:       The live request_messages list (mutated in-place).
        context_window: The model's total context window size in tokens.
        reserve_tokens: Headroom kept free for generation. For local backends
                        (Ollama num_ctx) the prompt and the completion share the
                        same window, so this should be the model's
                        max_output_tokens — a flat 1500 leaves a near-full
                        prompt with almost no room to generate.
    """
    # For production runs with reserve_tokens > 1500, add safety margin for tool definitions
    # schema (injected into prompt by the backend) and heuristic token estimation variance,
    # ensuring prompt tokens never saturate the physical context slot.
    safety_margin = int(reserve_tokens * 0.5) if reserve_tokens > 1500 else 0
    budget = max(4000, context_window - max(1500, reserve_tokens) - safety_margin)
    total = sum(estimate_tokens(m) for m in messages)
    if total <= budget:
        return []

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
            stub = "[Playbook Cleared]"
        else:
            stub = _build_hollow_stub(tool_name, m.get("content", ""))

        m["content"] = stub
        m.pop("_tokens", None)
        total -= old_tokens - estimate_tokens(m)

    if total <= budget:
        return []

    # ── Phase 2: drop oldest messages ────────────────────────────────────────
    # Identify anchors to preserve: system prompt, original user task anchor,
    # and the latest user message (the active turn's prompt).
    system_idx: int | None = None
    first_user_idx: int | None = None
    last_user_idx: int | None = None
    for i, m in enumerate(messages):
        role = m.get("role")
        if role == "system" and system_idx is None:
            system_idx = i
        if role == "user":
            if first_user_idx is None:
                first_user_idx = i
            last_user_idx = i

    # Pin the active iteration's assistant tool_calls + trailing tool responses
    # so Phase 2 never evicts tool outputs the LLM has not yet seen. Prior
    # completed turns (before last_user_idx) still evict normally.
    active_asst_idx = max(
        (idx for idx, m in enumerate(messages) if m.get("role") == "assistant"),
        default=-1,
    )
    active_tool_group: set[int] = set()
    if (
        active_asst_idx >= 0
        and (last_user_idx is None or active_asst_idx > last_user_idx)
        and messages[active_asst_idx].get("tool_calls")
    ):
        trailing_tools = {
            idx
            for idx in range(active_asst_idx + 1, len(messages))
            if messages[idx].get("role") == "tool"
        }
        if trailing_tools:
            active_tool_group = {active_asst_idx} | trailing_tools

    pinned = {
        idx
        for idx in (system_idx, first_user_idx, last_user_idx)
        if idx is not None
    } | active_tool_group

    evicted: list[str] = []
    i = 0
    while i < len(messages):
        # When Phase 2 evicts messages, reserve headroom for the injected eviction ledger notice
        notice_headroom = 0
        if evicted:
            ledger = "<evicted_history>\n" + "\n".join(evicted[-15:]) + "\n</evicted_history>"
            notice_headroom = estimate_tokens(
                {"role": "user", "content": f"<system_notice>\n{ledger}\n</system_notice>"}
            )
        if total + notice_headroom <= budget:
            break

        if i not in pinned:

            m = messages[i]
            indices_to_remove: set[int] = {i}

            # 1. Assistant message declaring tool calls: evict assistant and all matching child tool responses
            if m.get("role") == "assistant" and m.get("tool_calls"):
                tc_ids = {
                    tc.get("id")
                    for tc in m.get("tool_calls", [])
                    if isinstance(tc, dict) and tc.get("id")
                }
                if tc_ids:
                    for k in range(len(messages)):
                        if (
                            messages[k].get("role") == "tool"
                            and messages[k].get("tool_call_id") in tc_ids
                        ):
                            indices_to_remove.add(k)

            # 2. Tool response message: evict parent assistant and all sibling tool responses
            elif m.get("role") == "tool":
                t_id = m.get("tool_call_id")
                parent_idx = None
                for k in range(len(messages)):
                    if messages[k].get("role") == "assistant" and messages[k].get("tool_calls"):
                        p_ids = {
                            tc.get("id")
                            for tc in messages[k].get("tool_calls", [])
                            if isinstance(tc, dict) and tc.get("id")
                        }
                        if t_id and t_id in p_ids:
                            parent_idx = k
                            break
                if parent_idx is not None:
                    indices_to_remove.add(parent_idx)
                    p_ids = {
                        tc.get("id")
                        for tc in messages[parent_idx].get("tool_calls", [])
                        if isinstance(tc, dict) and tc.get("id")
                    }
                    for k in range(len(messages)):
                        if (
                            messages[k].get("role") == "tool"
                            and messages[k].get("tool_call_id") in p_ids
                        ):
                            indices_to_remove.add(k)

            # 3. Plain user/assistant message with no tool-call linkage: evict it
            # together with its immediate successor (if unpinned and itself
            # plain). Evicting a lone message here would leave its role-partner
            # orphaned next to the pinned first-user anchor once the budget
            # check stops the loop, producing two adjacent messages of the same
            # role — which breaks the strict user/assistant alternation some
            # backends (e.g. Anthropic) require. When the immediate successor is
            # the pinned active user turn (last_user_idx) and an older
            # first_user_idx anchor exists, pair with first_user_idx instead so
            # the current user prompt is never dropped in favor of Turn 1.
            else:
                next_idx = i + 1
                if next_idx < len(messages) and next_idx not in pinned:
                    nxt = messages[next_idx]
                    if nxt.get("role") != "tool" and not (
                        nxt.get("role") == "assistant" and nxt.get("tool_calls")
                    ):
                        indices_to_remove.add(next_idx)
                elif (
                    next_idx == last_user_idx
                    and first_user_idx is not None
                    and first_user_idx != last_user_idx
                    and first_user_idx < i
                ):
                    indices_to_remove.add(first_user_idx)

            # Record eviction summaries in chronological (ascending) index order
            for idx in sorted(indices_to_remove):
                summary = _eviction_summary(messages[idx])
                if summary:
                    evicted.append(summary)

            # Atomically evict all identified indices in reverse order to preserve indexing
            for idx in sorted(indices_to_remove, reverse=True):
                removed = messages.pop(idx)
                total -= estimate_tokens(removed)
                pinned = {p - 1 if p > idx else p for p in pinned if p != idx}
                if first_user_idx is not None:
                    if idx == first_user_idx:
                        first_user_idx = None
                    elif idx < first_user_idx:
                        first_user_idx -= 1
                if last_user_idx is not None:
                    if idx == last_user_idx:
                        last_user_idx = None
                    elif idx < last_user_idx:
                        last_user_idx -= 1
                if idx < i:
                    i -= 1
        elif (
            last_user_idx is not None
            and i == last_user_idx
            and first_user_idx is not None
            and first_user_idx != last_user_idx
            and first_user_idx < i
        ):
            # All intermediate messages between first_user_idx and last_user_idx
            # were evicted (e.g. tool-call turns) and total is still over budget:
            # evict the older first_user_idx anchor so the active user turn survives.
            removed = messages.pop(first_user_idx)
            total -= estimate_tokens(removed)
            summary = _eviction_summary(removed)
            if summary:
                evicted.append(summary)
            pinned = {
                p - 1 if p > first_user_idx else p
                for p in pinned
                if p != first_user_idx
            }
            if last_user_idx > first_user_idx:
                last_user_idx -= 1
            if first_user_idx < i:
                i -= 1
            first_user_idx = None
        else:
            i += 1

    # ── Phase 3: truncate oversized active tool results ──────────────────────
    # If all unpinned history is gone and active tool outputs still push total
    # above budget, truncate those tool results in-place rather than dropping
    # the active tool call pair.
    notice_headroom = 0
    if evicted:
        ledger = "<evicted_history>\n" + "\n".join(evicted[-15:]) + "\n</evicted_history>"
        notice_headroom = estimate_tokens(
            {"role": "user", "content": f"<system_notice>\n{ledger}\n</system_notice>"}
        )

    if total + notice_headroom > budget:
        cur_last_asst = max(
            (idx for idx, m in enumerate(messages) if m.get("role") == "assistant"),
            default=-1,
        )
        active_tools = [
            m
            for idx, m in enumerate(messages)
            if idx > cur_last_asst and m.get("role") == "tool"
        ]
        if active_tools:
            non_tool_tokens = total - sum(estimate_tokens(m) for m in active_tools)
            available_tokens = max(0, budget - notice_headroom - non_tool_tokens)
            per_tool_budget = max(55, available_tokens // len(active_tools))
            for tm in active_tools:
                if estimate_tokens(tm) > per_tool_budget:
                    _truncate_active_tool_content(tm, per_tool_budget)

    return evicted



