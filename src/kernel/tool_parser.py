# Citrine v0.1.5
# src/kernel/tool_parser.py
# Purpose: Tool-call input validation and extraction.
#
# Owns:
#   - sanitize_json_arguments(): validates tool_call argument JSON, marks
#     malformed calls with _citrine_error, deep-copies to avoid mutation.
#   - extract_xml_tools(): extracts Hermes/Mythos-style XML-wrapped tool
#     calls from agent text and thinking text (model quirk workaround).
#
# Does NOT own:
#   - Tool dispatch or execution (agent_loop.py → tool_executor.py).
#   - Streaming or chunk parsing (streaming.py, stream_filters.py).
#   - Tool schema definitions (src/tools/builtin/ + CitrineToolBox).

import copy
import re
import json
import uuid
import xml.etree.ElementTree as ET
from typing import Optional, Tuple, List, Any


def sanitize_json_arguments(tool_calls: List[dict]) -> List[dict]:
    """Validate each tool call's `function.arguments` as parseable JSON.

    Malformed arguments are replaced with `"{}"` and the call is marked with
    `_citrine_error` so the dispatch loop can surface a clear error instead of
    crashing litellm on the next request. Returns a deep-copied list — the
    input tool_calls are never mutated.
    """
    sanitized = []
    for tc in tool_calls:
        tc_copy = copy.deepcopy(tc)
        args_str = "{}"
        try:
            args_str = tc_copy.get("function", {}).get("arguments", "{}")
            if not isinstance(args_str, str):
                args_str = json.dumps(args_str)
            json.loads(args_str)
        except json.JSONDecodeError:
            if "function" in tc_copy:
                tc_copy["_citrine_error"] = f"[TOOL ERROR] arguments were not valid JSON: {args_str[:200]}"
                tc_copy["function"]["arguments"] = "{}"
        sanitized.append(tc_copy)
    return sanitized

def extract_xml_tools(
    agent_text: str,
    thinking_text: str,
    tool_calls: Optional[List[dict]] = None
) -> Tuple[Optional[List[dict]], str, str]:
    """
    Self-healing intercept for model quirk: extract tool calls wrapped in XML tags.
    This is purely to support `qwmythos` which emits Hermes-style XML function calling.
    We match code blocks first and ignore them, so that if the model is just 
    "talking about" tools in markdown code, it doesn't accidentally execute them.

    Returns:
        (tool_calls, cleaned_agent_text, cleaned_thinking_text)
    """
    if tool_calls is not None:
        tool_calls = list(tool_calls) # Copy
    else:
        tool_calls = None

    tool_pattern = r"(```.*?```|`.*?`)|<([a-zA-Z0-9_]+)([^>]*)>\s*(.*?)\s*</\2>"
    
    # Some models mistakenly place tool calls inside their <think> blocks
    texts_to_check = [("agent", agent_text), ("thinking", thinking_text)]
    
    for text_type, current_text in texts_to_check:
        matches = list(re.finditer(tool_pattern, current_text, re.DOTALL | re.IGNORECASE))
        
        if matches:
            if not isinstance(tool_calls, list):
                tool_calls = []
            
            for match in matches:
                # If group 1 matched, it's a code block (inline or block). Skip it.
                if match.group(1) is not None:
                    continue
            
                try:
                    tag_name = match.group(2).lower()
                    inner_content = match.group(4).strip()
                
                    name = None
                    arguments = {}
                
                    wrapper_tags = {"tool_code", "tool_call", "tool", "function_call", "call", "action", "invoke"}

                    if tag_name in wrapper_tags:
                        # 1. Try parsing as pure JSON
                        if inner_content.startswith("{") and inner_content.endswith("}"):
                            try:
                                payload = json.loads(inner_content)
                                name = payload.get("name")
                                arguments = payload.get("arguments", {})
                                
                                # Fallback for flattened JSON formats (e.g. {"action": "list_dir", "path": "."})
                                if not name and "action" in payload:
                                    name = payload.get("action")
                                    arguments = {k: v for k, v in payload.items() if k != "action"}
                            except json.JSONDecodeError:
                                pass
                    
                        # 2. Mythos/Hermes format: <function=name> ... </function>
                        if not name:
                            func_match = re.search(r"<function=([^>]+)>\s*(.*?)\s*</function>", inner_content, re.DOTALL | re.IGNORECASE)
                            if func_match:
                                name = func_match.group(1).strip()
                                params_text = func_match.group(2)
                            
                                param_pattern = r"<parameter=([^>]+)>\s*(.*?)\s*</parameter>"
                                for p_match in re.finditer(param_pattern, params_text, re.DOTALL | re.IGNORECASE):
                                    p_key = p_match.group(1).strip()
                                    p_val = p_match.group(2).strip()
                                    arguments[p_key] = p_val
                                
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
                                            arguments = json.loads(args_text)
                                        except json.JSONDecodeError:
                                            arguments = args_text
                                    elif len(args_node) > 0:
                                        arguments = {child.tag: (child.text or "").strip() for child in args_node}
                                    elif args_text:
                                        arguments = args_text
                            except ET.ParseError:
                                pass

                    if name and isinstance(name, str):
                        tc = {
                            "id": f"call_{uuid.uuid4().hex[:8]}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments) if not isinstance(arguments, str) else arguments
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
