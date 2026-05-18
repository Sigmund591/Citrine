# Citrine v0.0.2
# src/core/llm_utils.py
# Version: 1
# Purpose: Core LLM text parsing utilities.
# Primary: ReasoningTagRegistry, extract_thinking, strip_internal_tags, extract_tool_calls.

import re
import logging
REASONING_TAGS = (
    ("<think>", "</think>"),
)

OPEN_TAGS = tuple(tag[0] for tag in REASONING_TAGS)
CLOSE_MAP = {tag[0]: tag[1] for tag in REASONING_TAGS}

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

def extract_thinking(text: str) -> tuple[str, str]:
    """
    Extracts <think> blocks from the model response.
    Returns (thinking_content, final_text) so callers can display them separately.
    The final_text has all internal tags stripped.
    """
    if not text:
        return "", ""

    thinking_parts = []
    # Only walk the <think> pattern which is the first in _TAG_PATTERNS
    think_pattern = _TAG_PATTERNS[0]
    for match in think_pattern.finditer(text):
        thinking_parts.append(match.group(1).strip())

    thinking = "\n\n".join(t for t in thinking_parts if t)
    return thinking, strip_internal_tags(text)



def strip_markdown_wrappers(text: str) -> str:
    """Strips markdown code block wrappers (e.g., ```json) from text."""
    if not text:
        return ""
    # Safely remove leading ```[lang]\n and trailing \n```
    import re
    text = re.sub(r'^\s*```[a-zA-Z0-9_-]*\r?\n?', '', text)
    text = re.sub(r'\r?\n?\s*```\s*$', '', text)
    return text

def extract_xml_tag(text: str, tag_name: str) -> str | None:
    """Extracts the content of the first matched XML tag."""
    if not text:
        return None
    pattern = rf"<{tag_name}[^>]*>\s*(.*?)\s*</{tag_name}>"
    match = re.search(pattern, text, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else None

def extract_xml_tags_with_attr(text: str, tag_name: str, attr_name: str) -> list[tuple[str, str]]:
    """Extracts all matched XML tags and their specified attribute. Returns list of (attr_value, content)."""
    if not text:
        return []
    
    # Matches <tag attr="value">content</tag> or <tag attr='value'>content</tag> or <tag attr=value>content</tag>
    pattern = rf'<{tag_name}[^>]*?\s+{attr_name}=(?:[\"\'](.*?)[\"\']|([^\s>]+))[^>]*>(?:\r?\n)?(.*?)(?:\r?\n)?</{tag_name}>'
    matches = re.finditer(pattern, text, flags=re.DOTALL | re.IGNORECASE)
    
    results = []
    for match in matches:
        attr_val = match.group(1) or match.group(2)
        content = match.group(3)
        results.append((attr_val.strip(), content))
        
    return results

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
