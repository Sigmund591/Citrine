# Citrine
# src/agents/response_parser.py
# Purpose: Extract actionable next steps and sanitize leaked tool/parameter XML
#          or JSON syntax from raw model responses.

from __future__ import annotations

import ast
import json
import re

from src.core.schemas import FINAL_TEXT_KEYS

__all__ = [
    "extract_suggested_next_steps_and_clean",
    "resolve_final_answer",
]

_RE_BRACKETS_ANY = re.compile(r"\[.*?\]", re.DOTALL)
_RE_BRACKETS_CAPTURE = re.compile(r"\[(.*?)\]", re.DOTALL)
_RE_QUOTED_STRINGS = re.compile(r"['\"]([^'\"]+)['\"]")

_RE_FENCED_FINAL_ANSWER = re.compile(
    r"```(final_answer|tool_code|tool_call|tool|json)?\s*(\{.*?\})\s*(?:```|$)",
    re.DOTALL | re.IGNORECASE,
)
_RE_NEXT_STEPS_XML = re.compile(
    r"(?:<tool_call>)?\s*<function=next_steps>\s*(?:<parameter=next_steps>)?(.*?)(?:</parameter>)?\s*(?:</function>)?\s*(?:</tool_call>)?",
    re.DOTALL | re.IGNORECASE,
)
_RE_TOOL_CALL_BLOCK = re.compile(
    r"<tool_call>.*?(?:</tool_call>|$)", re.DOTALL | re.IGNORECASE
)
_RE_LEAKED_TOOL_TAGS = re.compile(
    r"</?(?:tool_call|function(?:=[^>]+)?|parameter(?:=[^>]+)?)>",
    re.IGNORECASE,
)
_RE_PY_NEXT_STEPS = re.compile(r"next_steps\s*=\s*(\[.*?\])", re.DOTALL | re.IGNORECASE)
_RE_BARE_JSON_END = re.compile(
    r"(\{\s*\"(?:content|next_steps|name)\".*?\})\s*$", re.DOTALL | re.IGNORECASE
)
_RE_STRIP_HEADER_MARKDOWN = re.compile(r"[*#_:`]")
_RE_LIST_ITEM_PREFIX = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.+)$")
_RE_STRIP_ITEM_MARKDOWN = re.compile(r"[*_`]")
_RE_CLOSING_CHOICE_QUESTION = re.compile(
    r"(?:(?:do you want to|would you like to|want to|shall we|should we)\s+)(.+?)\s*,\s*or\s+(.+?)\??$",
    re.IGNORECASE,
)


def _parse_list_payload(payload: str) -> list[str]:
    """Safely parse next_steps strings from JSON, Python literal, or bracketed string formats."""
    payload = payload.strip()
    if not payload:
        return []

    # 1. Try JSON / dict
    try:
        data = json.loads(payload)
        if isinstance(data, dict):
            ns = data.get("next_steps") or data.get("steps") or []
            if isinstance(ns, list):
                return [str(x).strip() for x in ns if str(x).strip()][:3]
        elif isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()][:3]
    except Exception:
        pass

    # 2. Try ast.literal_eval for Python list syntax e.g. ["Step 1", "Step 2"]
    try:
        match_bracket = _RE_BRACKETS_ANY.search(payload)
        if match_bracket:
            val = ast.literal_eval(match_bracket.group(0))
            if isinstance(val, list):
                return [str(x).strip() for x in val if str(x).strip()][:3]
    except Exception:
        pass

    # 3. Fallback regex search for quoted strings inside brackets
    match_bracket = _RE_BRACKETS_CAPTURE.search(payload)
    if match_bracket:
        inner = match_bracket.group(1)
        items = _RE_QUOTED_STRINGS.findall(inner)
        if items:
            return [item.strip() for item in items if item.strip()][:3]

    return []


_RE_OUTER_MARKDOWN_BLOCK = re.compile(
    r"^\s*```(?:markdown|md)\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE
)
_RE_FENCE_LINE = re.compile(r"^\s*```([a-zA-Z0-9_+-]*)\s*$")


def _unwrap_outer_markdown_block(text: str) -> str:
    """Unwrap a spurious outer ```markdown fence only when it wraps the entire response."""
    m_outer = _RE_OUTER_MARKDOWN_BLOCK.match(text)
    if not m_outer:
        return text

    inner = m_outer.group(1)
    in_inner_fence = False
    for line in inner.splitlines():
        m_line = _RE_FENCE_LINE.match(line)
        if not m_line:
            continue
        lang = m_line.group(1).strip()
        if not in_inner_fence:
            in_inner_fence = True
        else:
            # A closing fence in Markdown never carries a language identifier.
            # Seeing one while already inside a fence means the earlier bare fence
            # closed the top-level ```markdown block and this line opened a new block.
            if lang:
                return text
            in_inner_fence = False

    if in_inner_fence:
        return text
    return inner


_FINAL_ANSWER_DICT_KEYS = frozenset({"content", "next_steps", "steps", "name", "arguments"})


def _is_final_or_steps_payload(data: dict, *, explicit_fence: bool = False) -> bool:
    """Return True when a parsed JSON dict is a final_answer or next_steps payload."""
    return (
        explicit_fence
        or "next_steps" in data
        or "steps" in data
        or data.get("name") in ("final_answer", "next_steps")
        or (
            "content" in data
            and set(data.keys()).issubset(_FINAL_ANSWER_DICT_KEYS)
        )
    )


def extract_suggested_next_steps_and_clean(text: str) -> tuple[str, list[str]]:
    """Extract actionable next steps and sanitize leaked tool/parameter syntax from raw text.

    Handles:
    - Spurious outer ```markdown blocks wrapping the entire response
    - Tool/XML call syntax (<tool_call>, <function=next_steps>, etc.)
    - Python assignments (next_steps = [...])
    - Bare JSON blocks ({"next_steps": [...]})
    - Markdown headers (### Next Steps)
    - Closing questions (Would you like to X, or Y?)
    """
    if not text:
        return "", []

    cleaned = _unwrap_outer_markdown_block(text)

    extracted: list[str] = []

    # 0. Fenced final_answer / tool_call / json block (closed or unclosed)
    for m_fence in _RE_FENCED_FINAL_ANSWER.finditer(cleaned):
        fence_lang = (m_fence.group(1) or "").strip().lower()
        payload = m_fence.group(2).strip()
        is_explicit_tool_fence = fence_lang in (
            "final_answer",
            "tool_code",
            "tool_call",
            "tool",
        )
        try:
            data = json.loads(payload)
            if isinstance(data, dict):
                if not _is_final_or_steps_payload(
                    data, explicit_fence=is_explicit_tool_fence
                ):
                    continue
                ns = data.get("next_steps") or data.get("steps") or []
                if isinstance(ns, list) and not extracted:
                    extracted = [str(x).strip() for x in ns if str(x).strip()][:3]
                text_before = cleaned[: m_fence.start()].strip()
                if not text_before and data.get("content"):
                    cleaned = str(data["content"]).strip()
                else:
                    cleaned = text_before
                break
        except Exception:
            if not is_explicit_tool_fence:
                continue
            items = _parse_list_payload(payload)
            if items and not extracted:
                extracted = items
            cleaned = cleaned[: m_fence.start()].strip()
            break

    # 1. Pseudo-tool call or Hermes XML targeting next_steps
    m_xml = _RE_NEXT_STEPS_XML.search(cleaned)
    if m_xml:
        payload = m_xml.group(1).strip()
        items = _parse_list_payload(payload)
        if items:
            extracted.extend(items)
        cleaned = cleaned[: m_xml.start()] + cleaned[m_xml.end() :]

    # 2. Generic unclosed or closed <tool_call> block containing next_steps or final_answer
    tool_call_match = _RE_TOOL_CALL_BLOCK.search(cleaned)
    if tool_call_match:
        payload = tool_call_match.group(0)
        items = _parse_list_payload(payload)
        if items and not extracted:
            extracted.extend(items)
        cleaned = cleaned[: tool_call_match.start()] + cleaned[tool_call_match.end() :]

    # 3. Strip any stray closing/opening tags from leaked tool wrappers
    cleaned = _RE_LEAKED_TOOL_TAGS.sub("", cleaned)

    # 4. Python-style assignment: next_steps = [...]
    m_py = _RE_PY_NEXT_STEPS.search(cleaned)
    if m_py:
        if not extracted:
            items = _parse_list_payload(m_py.group(1))
            if items:
                extracted.extend(items)
        cleaned = cleaned[: m_py.start()] + cleaned[m_py.end() :]

    # 5. Bare JSON dictionary at the end: {"next_steps": [...]} or {"content": ..., "next_steps": [...]}
    bare_json_match = _RE_BARE_JSON_END.search(cleaned)
    if bare_json_match:
        payload = bare_json_match.group(1).strip()
        try:
            data = json.loads(payload)
            if isinstance(data, dict) and _is_final_or_steps_payload(data):
                ns = data.get("next_steps") or data.get("steps") or []
                if isinstance(ns, list) and not extracted:
                    extracted = [str(x).strip() for x in ns if str(x).strip()][:3]
                text_before = cleaned[: bare_json_match.start()].strip()
                if not text_before and data.get("content"):
                    cleaned = str(data["content"]).strip()
                else:
                    cleaned = text_before
        except Exception:
            pass

    cleaned = cleaned.rstrip()

    # 6. Look for explicit lists following a next-steps/options/follow-up header
    if not extracted:
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        header_idx = -1
        for i, line in enumerate(lines):
            clean_l = _RE_STRIP_HEADER_MARKDOWN.sub("", line).strip().lower()
            if clean_l in (
                "next steps",
                "suggested next steps",
                "potential next steps",
                "follow-ups",
                "options",
                "what next",
                "suggestions",
                "next actions",
            ) or clean_l.startswith("next step"):
                header_idx = i
                break

        if header_idx != -1 and header_idx < len(lines) - 1:
            for line in lines[header_idx + 1 :]:
                m = _RE_LIST_ITEM_PREFIX.match(line)
                if m:
                    item = _RE_STRIP_ITEM_MARKDOWN.sub("", m.group(1)).strip()
                    if item:
                        extracted.append(item[:80])
                elif extracted:
                    break

    # 7. Closing question offering choices ("Want to X, or Y?")
    if not extracted:
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        if lines:
            last_line = lines[-1]
            question_match = _RE_CLOSING_CHOICE_QUESTION.search(last_line)
            if question_match:
                opt1 = question_match.group(1).strip()
                opt2 = question_match.group(2).rstrip("?").strip()
                opt1 = _RE_STRIP_ITEM_MARKDOWN.sub("", opt1)
                opt2 = _RE_STRIP_ITEM_MARKDOWN.sub("", opt2)
                if opt1 and opt2 and len(opt1) < 60 and len(opt2) < 60:
                    extracted = [
                        opt1[:1].upper() + opt1[1:],
                        opt2[:1].upper() + opt2[1:],
                    ]

    return cleaned.strip(), extracted[:3]


def resolve_final_answer(
    arguments: object, fallback_text: str | None = None
) -> tuple[str, list[str]]:
    """Resolve the user-visible text and next steps of a final_answer payload.

    Single resolver shared by the agent loop (empty-answer guard and delivery)
    and the Web history projection, so what is validated, delivered, and replayed
    is the same text. Falls back to ``fallback_text`` (streamed prose) when the
    payload carries no text, then strips leaked tool syntax. Explicit
    ``next_steps`` win over steps extracted from the text.
    """
    args = arguments
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            args = parsed

    next_steps: list[str] = []
    if isinstance(args, dict):
        text = ""
        for key in FINAL_TEXT_KEYS:
            if args.get(key):
                text = str(args[key])
                break
        raw_steps = args.get("next_steps", [])
        if isinstance(raw_steps, str):
            raw_steps = [raw_steps]
        if isinstance(raw_steps, list):
            next_steps = [str(x).strip() for x in raw_steps if str(x).strip()]
    else:
        text = str(args) if args else ""

    if not text.strip() and fallback_text and fallback_text.strip():
        text = fallback_text.strip()

    cleaned, extracted = extract_suggested_next_steps_and_clean(text)
    return cleaned, next_steps or extracted
