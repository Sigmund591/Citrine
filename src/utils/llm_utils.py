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
_DELETE_PUNCT_TABLE = str.maketrans("", "", "".join(_DENSE_PUNCT))


def estimate_tokens(text: str) -> int:
    """Estimate the token count for a string using a consistent heuristic.

    Returns an integer estimate. Callers should add their own overhead
    constants for structural tokens (role headers, tool_calls, etc.).
    """
    if not text:
        return 0
    length = len(text)
    sample = text[:2000] if length > 2000 else text
    punct_count = len(sample) - len(sample.translate(_DELETE_PUNCT_TABLE))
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


def truncate_lines_middle(
    lines: list[str],
    max_chars: int,
    start_line: int | None = None,
    path: str | None = None,
    custom_notice: str | None = None,
) -> str:
    """Slice the middle out of a list of pre-formatted lines, keeping ~45% of
    `max_chars` from the head and ~45% from the tail (the remaining ~10% is
    reserved for the `<system_notice>` stub), then join them back into one
    string.

    Unlike `truncate_output`'s raw character split, this respects line
    boundaries — required when each line carries positional metadata (e.g.
    `read_file`'s `NNNN | ` line-number prefixes) that a mid-line cut would
    corrupt. This is the single authority for that 45/45 split: both
    `read_file` and (where applicable) other line-oriented tools call this
    instead of reimplementing their own top/bottom accumulation loop.

    When `custom_notice` is provided, it is rendered inside the notice stub.
    When `start_line` is provided, the `<system_notice>` stub includes the
    exact range of hidden line numbers and actionable instructions on how to
    read the omitted lines (if `path` is also provided).
    """
    total_chars = sum(len(line) for line in lines)
    if total_chars <= max_chars:
        return "".join(lines)

    half_budget = int(max_chars * 0.45)

    top_lines: list[str] = []
    top_chars = 0
    for line in lines:
        if top_chars + len(line) > half_budget:
            break
        top_lines.append(line)
        top_chars += len(line)

    bottom_lines: list[str] = []
    bottom_chars = 0
    for line in reversed(lines):
        if bottom_chars + len(line) > half_budget:
            break
        bottom_lines.append(line)
        bottom_chars += len(line)
    bottom_lines.reverse()

    hidden_count = len(lines) - len(top_lines) - len(bottom_lines)

    if custom_notice is not None:
        msg = f"[... {hidden_count} LINES TRUNCATED: {custom_notice} ...]"
    elif start_line is not None:
        hidden_start = start_line + len(top_lines)
        hidden_end = start_line + len(lines) - len(bottom_lines) - 1
        msg = f"[... {hidden_count} LINES TRUNCATED: Lines {hidden_start} to {hidden_end} hidden to save context space"
        if path:
            msg += f". To read the middle, call read_file with path='{path}', start_line={hidden_start}, end_line={hidden_end}"
        msg += " ...]"
    else:
        msg = f"[... {hidden_count} LINES TRUNCATED ...]"

    stub = f"\n<system_notice>\n{msg}\n</system_notice>\n\n"

    return "".join(top_lines) + stub + "".join(bottom_lines)
