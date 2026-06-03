# Citrine v0.0.8
# src/agents/streaming.py
# Version: 1
# Purpose: Encapsulates streaming from the kernel, parsing reasoning tags, and updating the UI.

import time
from typing import Optional, Any

import re
from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter
from src.core.tts_engine import tts
import asyncio

# Min interval between UI flushes during streaming (50ms = 20fps update rate).
_STREAM_FLUSH_MS = 150
# Telemetry update cadence during streaming (every Nth chunk).
_STREAM_TELEMETRY_EVERY = 10

class StreamHandler:
    def __init__(self, kernel: KernelAdapter, ui: Any, synthesizer_model: str, context_window: int):
        self.kernel = kernel
        self.ui = ui
        self.synthesizer_model = synthesizer_model
        self.context_window = context_window

    async def stream_response(self, request: KernelRequest) -> tuple[str, dict[str, Any], list | None, str, str]:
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
                self.ui.stream_chunk(pending_text)
                pending_text = ""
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
                        clean_text = re.sub(r'[*_~`#]+', '', tts_buffer)
                        clean_text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', clean_text)
                        if clean_text.strip():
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
                pass # tool_calls are extracted from raw text later, no need to save here
            elif kind == "agent":
                agent_list.append(text)
                
                # Toggle code block tracking so she doesn't read Python aloud
                if "```" in text:
                    in_code_block = not in_code_block
                    
                if not in_code_block and "```" not in text:
                    tts_buffer += text
                    
                    # Flush to audio queue on sentence boundaries or newlines
                    # Loop in case multiple sentences arrive in one chunk
                    while True:
                        # Negative lookbehinds prevent premature flushing on list items (1. ) and abbreviations.
                        match = re.search(r'(?<!\bMr)(?<!\bMrs)(?<!\bDr)(?<!\d)[.?!]\s+|\n', tts_buffer)
                        if not match:
                            break
                            
                        end_index = match.end()
                        sentence = tts_buffer[:end_index]
                        tts_buffer = tts_buffer[end_index:]
                        
                        # Clean markdown formatting so the TTS doesn't try to pronounce it
                        clean_text = re.sub(r'[*_~`#]+', '', sentence)
                        clean_text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', clean_text)
                        
                        if clean_text.strip():
                            tts.speak(clean_text)

            if kind not in ("hidden", "tool_call"):
                pending_text += text
                now = time.monotonic()
                if (now - last_flush) * 1000 >= _STREAM_FLUSH_MS:
                    flush_pending()

        current_kind = None
        pending_kind = None

        try:
            async for chunk in self.kernel.generate_stream(request):
                # generate_stream yields the telemetry dict as its final item.
                if isinstance(chunk, dict):
                    telemetry_data = chunk
                    continue
                if not chunk:
                    continue

                if isinstance(chunk, tuple) and len(chunk) == 2:
                    raw_buffer_list.append(chunk[1])
                else:
                    raw_buffer_list.append(chunk)
                chunks_seen += 1

                if isinstance(chunk, tuple) and len(chunk) == 2:
                    kind, text = chunk
                    dispatch_event(kind, text)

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
                clean_text = re.sub(r'[*_~`#]+', '', tts_buffer)
                clean_text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', clean_text)
                if clean_text.strip():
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
        raw_buffer = "".join(raw_buffer_list)
        thinking_text = "".join(thinking_list)
        agent_text = "".join(agent_list)
        return raw_buffer, telemetry_data, tool_calls, thinking_text, agent_text  # type: ignore
