# Citrine v0.2.0
# src/utils/llm_utils.py
# Version: 2
# Purpose: Core LLM text parsing utilities.
# Primary: truncate_output, estimate_tokens.

import logging

logger = logging.getLogger(__name__)

# ─── Token Estimation ────────────────────────────────────────────────────────
# Single canonical token estimator. All callers in the codebase route here.
#
# Why a heuristic instead of tiktoken/litellm.token_counter?
#   1. Citrine targets local models (Ollama) which rarely have tokenizer support.
#   2. tiktoken's cl100k_base is OpenAI-specific — wrong for Qwen/Gemma/etc.
#   3. litellm.token_counter silently falls back to len//4 for unknown models.
#   4. Consistency matters more than precision for budget management.
#
# The //4 ratio is the standard industry heuristic (1 token ≈ 4 chars).


def estimate_tokens(text: str) -> int:
    """Estimate the token count for a string using a consistent heuristic.

    Returns an integer estimate. Callers should add their own overhead
    constants for structural tokens (role headers, tool_calls, etc.).
    """
    return len(text) // 4

def truncate_output(
    text: str, max_lines: int | None = None, max_chars: int | None = None
) -> str:
    """Centralized truncation utility."""
    if max_lines is not None:
        lines = text.splitlines(keepends=True)
        if len(lines) > max_lines:
            half_lines = max_lines // 2
            head = "".join(lines[:half_lines])
            tail = "".join(lines[-half_lines:])
            text = f"{head}\n<system_notice>\n[... {len(lines) - max_lines} LINES TRUNCATED ...]\n</system_notice>\n{tail}"

    if max_chars is not None and len(text) > max_chars:
        half_chars = max_chars // 2
        head = text[:half_chars]
        tail = text[-half_chars:]
        text = f"{head}\n<system_notice>\n[... {len(text) - max_chars} CHARACTERS TRUNCATED ...]\n</system_notice>\n{tail}"

    return text


def truncate_head(
    text: str, max_chars: int, suffix: str = "... (truncated)"
) -> str:
    """Truncates text by keeping only the head, discarding the rest."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + suffix
