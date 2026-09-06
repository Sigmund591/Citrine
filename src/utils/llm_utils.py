# Citrine v0.3.0
# src/utils/llm_utils.py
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
# Uses a two-tier density model:
#   - Plain prose / natural language:  ~4.0 chars/token (standard heuristic)
#   - Code / JSON / structured output: ~3.0 chars/token (punctuation-dense)

_DENSE_PUNCT = frozenset('{}[]();:"\',.<>!=+-*/%&|^~@#$\\')


def estimate_tokens(text: str) -> int:
    """Estimate the token count for a string using a consistent heuristic.

    Returns an integer estimate. Callers should add their own overhead
    constants for structural tokens (role headers, tool_calls, etc.).
    """
    if not text:
        return 0
    length = len(text)
    sample = text[:2000] if length > 2000 else text
    punct_count = sum(1 for c in sample if c in _DENSE_PUNCT)
    density = punct_count / len(sample)
    chars_per_token = 3.0 if density > 0.12 else 4.0
    return int(length / chars_per_token)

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
