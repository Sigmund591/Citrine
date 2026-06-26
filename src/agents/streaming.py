# Citrine v0.1.0
# src/agents/streaming.py
# Version: 1
# Purpose: Encapsulates streaming from the kernel, parsing reasoning tags, and updating the UI.

import time
from typing import Optional, Any

import re
import json
import uuid
import xml.etree.ElementTree as ET
from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter
from src.core.tts_engine import tts
import asyncio

# Min interval between UI flushes during streaming (50ms = 20fps update rate).
_STREAM_FLUSH_MS = 150
# Telemetry update cadence during streaming (every Nth chunk).
_STREAM_TELEMETRY_EVERY = 10


def clean_for_tts(text: str) -> str:
    """Prepare text for TTS by translating symbols and removing emojis/markdown/xml."""
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("_", " underscore ")
    text = re.sub(r"[*~`#]+", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    # Strip common emoji ranges
    text = re.sub(r"[\U0001f300-\U0001f64f\U0001f680-\U0001f6ff\U0001f900-\U0001f9ff\U0001fa70-\U0001faff\u2600-\u26ff\u2700-\u27bf]", "", text)
    return text.strip()


class StreamHandler:
    def __init__(
        self,
        kernel: KernelAdapter,
        ui: Any,
        synthesizer_model: str,
        context_window: int,
    ):
        self.kernel = kernel
        self.ui = ui
        self.synthesizer_model = synthesizer_model
        self.context_window = context_window

    async def stream_response(
        self, request: KernelRequest
    ) -> tuple[str, dict[str, Any], list | None, str, str]:
        """
        Stream a response into the UI. Returns (raw_text, telemetry_dict, tool_calls, thinking_text, agent_text).

        Tool calls are parsed incrementally by KernelAdapter and returned at the end.

        Visual contract: emits sequential streaming panels per kind
        (thinking → agent → ...), finalizing each into the chat log as a
        complete Panel before opening the next.
        """

        raw_buffer_list = []
        thinking_list = []
        agent_list = []
        telemetry_data: dict[str, Any] = {}
        current_kind: Optional[str] = None
        chunks_seen = 0
        start_time = time.monotonic()
        last_flush = start_time
        pending_text = ""
        pending_kind: Optional[str] = None
        in_code_block = False
        tts_buffer = ""

        def open_panel(kind: str) -> None:
            if kind == "thinking":
                title, style = "Thinking", "dim"
                self.ui.update_status(state="Thinking")
            elif kind == "tool_call":
                title, style = "Preparing Tool", "yellow"
                self.ui.update_status(state="Preparing Tool")
            else:
                title, style = self.synthesizer_model, "cyan"
                self.ui.update_status(state="Generating")
            self.ui.stream_begin(title, kind=kind, style=style)

        def flush_pending() -> None:
            nonlocal pending_text, pending_kind, last_flush
            if pending_text and pending_kind is not None and pending_kind != "hidden":  # type: ignore
                pending_text = pending_text.replace("<final_response>", "").replace(
                    "</final_response>", ""
                )

                hold_back = ""
                for i in range(
                    len(pending_text) - 1, max(-1, len(pending_text) - 20), -1
                ):
                    if pending_text[i] == "<":
                        partial = pending_text[i:]
                        if "<final_response>".startswith(
                            partial
                        ) or "</final_response>".startswith(partial):
                            hold_back = partial
                            pending_text = pending_text[:i]
                        break

                if pending_text:
                    self.ui.stream_chunk(pending_text)
                pending_text = hold_back
            last_flush = time.monotonic()

        def dispatch_event(kind: str, text: str) -> None:
            """Route a (kind, text) event from the parser to the UI, batching chunks."""
            nonlocal current_kind, pending_text, pending_kind, last_flush
            nonlocal in_code_block, tts_buffer
            if not text:
                return

            if kind != current_kind:
                # Absorb leading whitespace into the old panel to prevent flashing empty blue boxes
                if kind == "agent" and not text.strip() and current_kind is not None:
                    kind = current_kind
                else:
                    # Mode switch — flush any buffered text under the OLD kind first,
                    # then close the old panel and open a new one.
                    flush_pending()

                    if current_kind == "agent" and tts_buffer.strip():
                        clean_text = clean_for_tts(tts_buffer)
                        if clean_text:
                            tts.speak(clean_text)
                        tts_buffer = ""

                    if current_kind is not None and current_kind != "hidden":
                        self.ui.stream_finalize()

                    if kind != "hidden":
                        open_panel(kind)
                    else:
                        self.ui.update_status(state="Formatting Tool Call...")

                    current_kind = kind
                    pending_kind = kind

            if kind == "thinking":
                thinking_list.append(text)
            elif kind == "tool_call":
                pass  # tool_calls are extracted from raw text later, no need to save here
            elif kind == "agent":
                agent_list.append(text)

                # Toggle code block tracking so she doesn't read Python aloud
                if "```" in text:
                    if not in_code_block:
                        # We are entering a code block, add a spoken transition
                        tts_buffer += " Code snippet provided. "
                    in_code_block = not in_code_block

                if not in_code_block and "```" not in text:
                    tts_buffer += text

            if kind not in ("hidden", "tool_call"):
                pending_text += text
                now = time.monotonic()
                if (now - last_flush) * 1000 >= _STREAM_FLUSH_MS:
                    flush_pending()

        current_kind = None
        api_current_kind = None
        pending_kind = None
        force_thinking = False
        tag_holdback = ""

        try:
            async for chunk in self.kernel.generate_stream(request):
                # generate_stream yields the telemetry dict as its final item.
                if isinstance(chunk, dict):
                    telemetry_data = chunk
                    continue
                if not chunk:
                    continue

                chunks_seen += 1

                if isinstance(chunk, tuple) and len(chunk) == 2:
                    api_kind, text = chunk

                    # Reconstruct tags for the raw log buffer
                    if api_kind == "thinking":
                        if not thinking_list:
                            raw_buffer_list.append("<think>\n" + text)
                        else:
                            raw_buffer_list.append(text)
                    else:
                        if api_current_kind == "thinking" and api_kind != "thinking":
                            raw_buffer_list.append("\n</think>\n")
                        raw_buffer_list.append(text)
                        
                    api_current_kind = api_kind

                    # UI Presentation logic
                    ui_kind = api_kind
                    if ui_kind == "agent":
                        text_to_process = tag_holdback + text
                        tag_holdback = ""
                        
                        if "<" in text_to_process:
                            last_open = text_to_process.rfind("<")
                            if ">" not in text_to_process[last_open:] and len(text_to_process) - last_open < 10:
                                tag_holdback = text_to_process[last_open:]
                                text_to_process = text_to_process[:last_open]

                        if "<think>" in text_to_process:
                            force_thinking = True
                            text_to_process = text_to_process.replace("<think>", "").lstrip()
                        if "</think>" in text_to_process:
                            force_thinking = False
                            text_to_process = text_to_process.replace("</think>", "").strip()
                            
                        if force_thinking:
                            ui_kind = "thinking"
                            
                        text = text_to_process

                    dispatch_event(ui_kind, text)
                else:
                    raw_buffer_list.append(str(chunk))

                # Live token-rate updates during the stream.
                if chunks_seen % _STREAM_TELEMETRY_EVERY == 0:
                    elapsed = time.monotonic() - start_time
                    if elapsed > 0:
                        tps = chunks_seen / elapsed if elapsed > 0 else 0.0
                        self.ui.update_status(tps=tps)

                await asyncio.sleep(0)

            # End of stream — flush.
            flush_pending()

            if tts_buffer.strip():
                clean_text = clean_for_tts(tts_buffer)
                if clean_text:
                    tts.speak(clean_text)
                tts_buffer = ""

            if current_kind is not None and current_kind != "hidden":
                self.ui.stream_finalize()

        except Exception:
            # If streaming fails partway through, finalize whatever's in the
            # panel so the UI doesn't get stuck.
            try:
                flush_pending()
                if current_kind is not None and current_kind != "hidden":
                    self.ui.stream_finalize()
            except Exception:
                pass
            raise

        tool_calls = telemetry_data.pop("tool_calls", None) if telemetry_data else None
        if current_kind == "thinking":
            raw_buffer_list.append("\n</think>\n")
        raw_buffer = "".join(raw_buffer_list)
        thinking_text = "".join(thinking_list)
        agent_text = (
            "".join(agent_list)
            .replace("<final_response>", "")
            .replace("</final_response>", "")
        )

        # Self-healing intercept for model quirk: extract tool calls wrapped in XML tags.
        # We match code blocks first and ignore them, so that if the model is just 
        # "talking about" tools in markdown code, it doesn't accidentally execute them.
<<<<<<< HEAD
        tool_pattern = r"(```.*?```|`.*?`)|<(tool_code|tool_call|tool|function_call|call|action)>\s*(.*?)\s*</\2>"
=======
        tool_pattern = r"(```.*?```|`.*?`)|<([a-zA-Z0-9_]+)([^>]*)>\s*(.*?)\s*</\2>"
>>>>>>> 708475f (refactor: improve tool call extraction robustness by supporting multiple XML formats and ignoring code-blocked content)
        matches = list(re.finditer(tool_pattern, agent_text, re.DOTALL | re.IGNORECASE))
        
        if matches:
            if not isinstance(tool_calls, list):
                tool_calls = []
            
            for match in matches:
                # If group 1 matched, it's a code block (inline or block). Skip it.
                if match.group(1) is not None:
                    continue
                
                try:
<<<<<<< HEAD
                    inner_content = match.group(3).strip()
                    name = None
                    arguments = {}
                    
                    # 1. Try parsing as pure JSON
                    if inner_content.startswith("{") and inner_content.endswith("}"):
                        try:
                            payload = json.loads(inner_content)
                            name = payload.get("name")
                            arguments = payload.get("arguments", {})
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
=======
                    tag_name = match.group(2).lower()
                    inner_content = match.group(4).strip()
                    
                    name = None
                    arguments = {}
                    
                    wrapper_tags = {"tool_code", "tool_call", "tool", "function_call", "call", "action", "invoke"}
                    html_tags = {"a", "b", "i", "p", "div", "span", "img", "br", "ul", "li", "ol", "strong", "em", "code", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "table", "tr", "td", "th", "tbody", "thead"}
                    
                    if tag_name in wrapper_tags:
                        # 1. Try parsing as pure JSON
                        if inner_content.startswith("{") and inner_content.endswith("}"):
                            try:
                                payload = json.loads(inner_content)
                                name = payload.get("name")
                                arguments = payload.get("arguments", {})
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
                                
                    elif tag_name not in html_tags:
                        # 4. Direct tool tag format: <tool_name arg="val"> ... </tool_name>
                        name = match.group(2)
                        
                        try:
                            xml_elem = ET.fromstring(match.group(0))
                            arguments = dict(xml_elem.attrib)
                        except ET.ParseError:
                            # Fallback attribute extraction if ET fails
                            attr_matches = re.finditer(r'([a-zA-Z0-9_]+)="([^"]*)"', match.group(3))
                            for a_match in attr_matches:
                                arguments[a_match.group(1)] = a_match.group(2)
                                
                        # If no attributes, maybe inner content is JSON or pure text
                        if inner_content and not arguments:
                            if inner_content.startswith("{") and inner_content.endswith("}"):
                                try:
                                    arguments = json.loads(inner_content)
                                except json.JSONDecodeError:
                                    arguments = {"content": inner_content}
                            else:
                                arguments = {"content": inner_content}
>>>>>>> 708475f (refactor: improve tool call extraction robustness by supporting multiple XML formats and ignoring code-blocked content)
                    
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
                    
                    # Remove the xml tag from the clean text
                    agent_text = agent_text.replace(match.group(0), "")
                except Exception:
                    pass
            
            agent_text = agent_text.strip()

        return raw_buffer, telemetry_data, tool_calls, thinking_text, agent_text  # type: ignore
