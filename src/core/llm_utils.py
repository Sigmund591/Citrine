# Citrine v0.0.8
# src/core/llm_utils.py
# Version: 1
# Purpose: Core LLM text parsing utilities.
# Primary: ReasoningTagRegistry, extract_thinking, strip_internal_tags, extract_tool_calls.

import re
import logging
REASONING_TAGS = (
    ("<think>", "</think>"),
)

_TAG_PATTERNS = []
for o, c in REASONING_TAGS:
    tag_name = o.strip('<>')
    pattern = rf"<{re.escape(tag_name)}(?:\s[^>]*)?>(.*?){re.escape(c)}"
    _TAG_PATTERNS.append(re.compile(pattern, flags=re.DOTALL | re.IGNORECASE))

logger = logging.getLogger(__name__)

def strip_internal_tags(text: str) -> str:
    """Strips internal reasoning and tool tags for clean UI display."""
    if not text:
        return ""
    remaining = text
    for pattern in _TAG_PATTERNS:
        remaining = pattern.sub('', remaining)
    return remaining.strip()


def truncate_output(text: str, max_lines: int | None = None, max_chars: int | None = None) -> str:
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
