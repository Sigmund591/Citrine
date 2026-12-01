# Citrine
# src/tools/tool_parser.py
# Purpose: Single source of truth for tool call argument deserialization and parsing.
#          `tool_parser.sanitize_json_arguments()` is the sole deserializer for tool calls,
#          providing defensive extraction and validation across native JSON and XML fallbacks.
#
# Fallback Tiers:
# 1. Native Function Calling: Standard structured JSON tool_calls parsed directly by LiteLLM.
# 2. Hermes / Mythos XML: Handles models (e.g. `qwmythos`, Hermes-2/3) emitting `<function=name>`
#    or `<parameter=key>value</parameter>` XML blocks.
# 3. Generic XML / JSON Intercepts: Handles local models (DeepSeek R1, QwQ, etc.) that emit tool
#    wrappers (`<tool_call>`, `<invoke>`, etc.) or embed tool calls inside thinking blocks (`<think>`).

from __future__ import annotations

import copy
import json
import re
import uuid
import xml.etree.ElementTree as ET
from typing import cast

import orjson

from src.core.schemas import SanitizedToolCall, ToolCall

_RE_TOOL_PATTERN = re.compile(
    r"(```.*?```|`.*?`)|<([a-zA-Z0-9_]+)([^>]*)>\s*(.*?)\s*</\2>",
    re.DOTALL | re.IGNORECASE,
)
_RE_FENCE_BLOCK = re.compile(
    r"^```([a-zA-Z0-9_:-]+)\s*\n(.*?)```$",
    re.DOTALL | re.IGNORECASE,
)
_RE_HERMES_FUNCTION = re.compile(
    r"<function=([^>]+)>\s*(.*?)\s*</function>",
    re.DOTALL | re.IGNORECASE,
)
_RE_HERMES_PARAM = re.compile(
    r"<parameter=([^>]+)>\s*(.*?)\s*</parameter>",
    re.DOTALL | re.IGNORECASE,
)


def _parse_hermes_function(
    text: str, *, anchored: bool = False
) -> tuple[str, dict[str, str]] | None:
    """Parse a Hermes/Mythos `<function=name>...</function>` block.

    Args:
        text: XML snippet to inspect.
        anchored: When True, require `text` itself to start with `<function=name>`.

    Returns:
        `(tool_name, arguments)` if a valid Hermes function call is found, else None.
    """
    func_match = (
        _RE_HERMES_FUNCTION.match(text) if anchored else _RE_HERMES_FUNCTION.search(text)
    )
    if not func_match:
        return None
    name = func_match.group(1).strip()
    if not name:
        return None
    params_text = func_match.group(2)
    arguments: dict[str, str] = {}
    for p_match in _RE_HERMES_PARAM.finditer(params_text):
        p_key = p_match.group(1).strip()
        p_val = p_match.group(2).strip()
        arguments[p_key] = p_val
    return name, arguments


def sanitize_json_arguments(tool_calls: list[ToolCall]) -> list[SanitizedToolCall]:
    """Validate and parse each tool call's `function.arguments`.

    This is the single deserialization point for tool-call arguments: valid
    JSON is parsed here exactly once and attached as `_parsed_arguments` (a
    native dict) on the returned tool call, so every downstream consumer —
    target resolution, the HITL approval UI, registry dispatch — reads that
    dict instead of re-parsing `function.arguments` itself.

    `function.arguments` itself is deliberately left as a JSON string:
    these tool_call dicts get replayed verbatim as assistant `tool_calls` on
    the next turn's request (see `_dispatch_tool_calls`, which strips
    `_parsed_arguments` back off before persisting to the session log so it
    never reaches that wire payload), and the OpenAI-style tool-calling
    format litellm normalizes every provider to requires `arguments` to stay
    a JSON string there — sending a dict would break the next request.

    Malformed arguments are replaced with `"{}"` / `{}` and the call is
    marked with `_citrine_error` so the dispatch loop can surface a clear
    error instead of crashing litellm on the next request. Returns a
    deep-copied list — the input tool_calls are never mutated.
    """
    sanitized: list[SanitizedToolCall] = []
    for tc in tool_calls:
        tc_copy: SanitizedToolCall = cast(SanitizedToolCall, copy.deepcopy(tc))
        args_str = "{}"
        try:
            args_str = tc_copy.get("function", {}).get("arguments", "{}")
            if not isinstance(args_str, str):
                args_str = orjson.dumps(args_str, default=str).decode()
            parsed = orjson.loads(args_str)
            if isinstance(parsed, dict):
                if tc_copy.get("function", {}).get("name") == "call_tool":
                    raw_inner = parsed.get("arguments")
                    if isinstance(raw_inner, str):
                        if not raw_inner.strip():
                            parsed["arguments"] = {}
                        else:
                            try:
                                raw_inner = orjson.loads(raw_inner)
                                parsed["arguments"] = {} if raw_inner is None else raw_inner
                            except (orjson.JSONDecodeError, json.JSONDecodeError, TypeError):
                                pass
                    elif raw_inner is None:
                        parsed["arguments"] = {}
                tc_copy["_parsed_arguments"] = parsed
            else:
                tc_copy["_parsed_arguments"] = {}
        except (orjson.JSONDecodeError, json.JSONDecodeError):
            if "function" in tc_copy:
                tc_copy["_citrine_error"] = f"[TOOL ERROR] arguments were not valid JSON: {args_str[:200]}"
                tc_copy["function"]["arguments"] = "{}"
            tc_copy["_parsed_arguments"] = {}
        sanitized.append(tc_copy)
    return sanitized

def unwrap_tool_call(tool_name: str, args: dict) -> tuple[str, dict]:
    """Unwrap a `call_tool` proxy invocation into its underlying target tool and arguments.
    
    If the provided tool_name is not `call_tool`, it returns the original inputs.
    Gracefully handles string-encoded JSON arguments emitted by some models.
    """
    if tool_name == "call_tool" and isinstance(args, dict):
        inner_name = str(args.get("name", ""))
        inner_args = args.get("arguments", {})
        if isinstance(inner_args, str):
            if not inner_args.strip():
                inner_args = {}
            else:
                try:
                    inner_args = json.loads(inner_args)
                except (json.JSONDecodeError, TypeError):
                    inner_args = {}
        if not isinstance(inner_args, dict):
            inner_args = {}
        if inner_name:
            return inner_name, inner_args
    return tool_name, args if isinstance(args, dict) else {}


def extract_xml_tools(
    agent_text: str,
    thinking_text: str,
    tool_calls: list[ToolCall] | None = None
) -> tuple[list[ToolCall] | None, str, str]:
    """Self-healing intercept for model quirks: extract tool calls wrapped in XML tags.

    Supports local models that do not reliably use OpenAI-format function calling
    or emit tool calls within markdown or `<think>` channels.

    Parsing Strategy (3 Fallback Tiers):
    - Code Block Shield: Pre-filters markdown backticks (``` or `) so tool demonstrations
      or discussions in code blocks are never accidentally executed.
    - Tier 1 (Wrapper JSON): Matches wrapper tags (`<tool_call>`, `<tool_code>`, `<invoke>`,
      etc.) containing standard JSON payloads or flattened JSON (`{"action": ...}`).
    - Tier 2 (Hermes/Mythos): Matches `<function=name>` with `<parameter=key>value</parameter>`.
    - Tier 3 (Generic XML): Parses nested child tags via ElementTree as key-value pairs.

    Returns:
        Tuple of (tool_calls, cleaned_agent_text, cleaned_thinking_text)
    """
    if tool_calls is not None:
        tool_calls = list(tool_calls)  # Copy
    else:
        tool_calls = None

    # Priority 1: Native Function Calling is authoritative.
    # If native tool calls were returned by the provider, do not scan text or
    # reasoning channels for synthetic tool calls. This preserves the deliberate
    # decision boundary and protects against indirect prompt injection via reflected text.
    if tool_calls and len(tool_calls) > 0:
        return tool_calls, agent_text, thinking_text

    # Priority 2: Fallback extraction for models lacking native function calling.
    # Check agent_text first. If agent_text produces valid tool calls, do NOT scan
    # thinking_text, preventing scratchpad reflection from duplicating/injecting tools.
    for text_type in ("agent", "thinking"):
        if tool_calls and len(tool_calls) > 0:
            break

        current_text = agent_text if text_type == "agent" else thinking_text
        matches = list(_RE_TOOL_PATTERN.finditer(current_text))

        if matches:
            if not isinstance(tool_calls, list):
                tool_calls = []

            for match in matches:
                # Blockquote Shield: Ignore tool patterns inside markdown blockquotes (> ...)
                # Checks the current line and preceding continuous lines back to the
                # previous blank line without allocating copies of the preceding text.
                pos = match.start()
                line_start = current_text.rfind("\n", 0, pos)
                cur_line_start = 0 if line_start == -1 else line_start + 1
                if current_text[cur_line_start:pos].lstrip().startswith(">"):
                    continue

                is_in_blockquote = False
                curr_end = cur_line_start - 1
                while curr_end > 0:
                    prev_nl = current_text.rfind("\n", 0, curr_end)
                    prev_start = 0 if prev_nl == -1 else prev_nl + 1
                    line = current_text[prev_start:curr_end].strip()
                    if not line:
                        break
                    if line.startswith(">"):
                        is_in_blockquote = True
                        break
                    curr_end = prev_nl

                if is_in_blockquote:
                    continue

                tag_name = None
                inner_content = None

                # Check if group 1 matched (code block)
                if match.group(1) is not None:
                    block = match.group(1)
                    # Only final_answer is permitted within markdown fenced blocks
                    # (required by reasoning models emitting terminal deliverables in fences).
                    # Generic tool execution from code blocks is strictly shielded against
                    # secondary prompt injection from documentation or tool-call examples.
                    fence_match = _RE_FENCE_BLOCK.match(block)
                    if not fence_match:
                        continue
                    fence_lang = fence_match.group(1).lower()
                    if fence_lang != "final_answer":
                        continue
                    tag_name = fence_lang
                    inner_content = fence_match.group(2).strip()
                else:
                    tag_name = match.group(2).lower()
                    inner_content = match.group(4).strip()

                try:
                    name = None
                    arguments = {}

                    wrapper_tags = {"tool_code", "tool_call", "tool", "function_call", "call", "action", "invoke", "final_answer"}

                    if tag_name in wrapper_tags:
                        if tag_name == "final_answer":
                            name = "final_answer"
                            if inner_content.startswith("{") and inner_content.endswith("}"):
                                try:
                                    payload = orjson.loads(inner_content)
                                    if isinstance(payload, dict):
                                        if "content" in payload or "next_steps" in payload:
                                            arguments = payload
                                        elif "arguments" in payload and isinstance(payload["arguments"], dict):
                                            arguments = payload["arguments"]
                                        else:
                                            arguments = payload
                                except (orjson.JSONDecodeError, json.JSONDecodeError):
                                    arguments = {"content": inner_content}
                            else:
                                arguments = {"content": inner_content}
                        else:
                            # 1. Try parsing as pure JSON
                            if inner_content.startswith("{") and inner_content.endswith("}"):
                                try:
                                    payload = orjson.loads(inner_content)
                                    name = payload.get("name")
                                    arguments = payload.get("arguments", {})

                                    # Fallback for flattened JSON formats (e.g. {"action": "list_dir", "path": "."})
                                    if not name and "action" in payload:
                                        name = payload.get("action")
                                        arguments = {k: v for k, v in payload.items() if k != "action"}
                                except (orjson.JSONDecodeError, json.JSONDecodeError):
                                    pass

                        # 2. Mythos/Hermes format: <function=name> ... </function>
                        if not name:
                            hermes = _parse_hermes_function(inner_content)
                            if hermes:
                                name, arguments = hermes

                        # 3. Standard XML fallback using ET
                        if not name:
                            try:
                                # Wrap in a root element to ensure it's well-formed
                                xml_elem = ET.fromstring(f"<root>{inner_content}</root>")

                                name_node = xml_elem.find("name")
                                if name_node is not None and name_node.text:
                                    name = name_node.text.strip()

                                args_node = xml_elem.find("arguments")
                                if args_node is None:
                                    args_node = xml_elem.find("parameters")

                                if args_node is not None:
                                    args_text = (args_node.text or "").strip()

                                    if args_text.startswith("{") and args_text.endswith("}"):
                                        try:
                                            arguments = orjson.loads(args_text)
                                        except (orjson.JSONDecodeError, json.JSONDecodeError):
                                            arguments = args_text
                                    elif len(args_node) > 0:
                                        arguments = {child.tag: (child.text or "").strip() for child in args_node}
                                    elif args_text:
                                        arguments = args_text
                            except ET.ParseError:
                                pass
                    elif tag_name == "function":
                        # Bare Hermes/Mythos call emitted without an outer <tool_call> wrapper.
                        # Kept out of wrapper_tags so benign <function>...</function> prose stays
                        # intact, and skips the pseudo-tool `next_steps` handled by response_parser.
                        hermes = _parse_hermes_function(match.group(0), anchored=True)
                        if hermes and hermes[0].lower() != "next_steps":
                            name, arguments = hermes

                    if name and isinstance(name, str):
                        tc: ToolCall = {
                            "id": f"call_{uuid.uuid4().hex[:8]}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": orjson.dumps(arguments, default=str).decode() if not isinstance(arguments, str) else arguments
                            }
                        }
                        tool_calls.append(tc)

                    # Remove the xml tag from the clean text — but only when it was a
                    # recognized tool-call wrapper. Arbitrary or HTML tags the model
                    # emits as part of its visible answer must stay intact.
                    if name or tag_name in wrapper_tags:
                        if text_type == "agent":
                            agent_text = agent_text.replace(match.group(0), "")
                        else:
                            thinking_text = thinking_text.replace(match.group(0), "")
                except Exception:
                    pass

        agent_text = agent_text.strip()
        thinking_text = thinking_text.strip()

    return tool_calls, agent_text, thinking_text
