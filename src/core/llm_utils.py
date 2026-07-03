# Citrine v0.1.0
# src/core/llm_utils.py
# Version: 1
# Purpose: Core LLM text parsing utilities.
# Primary: truncate_output.

import logging

logger = logging.getLogger(__name__)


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
