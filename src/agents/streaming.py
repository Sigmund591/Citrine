# Citrine v0.2.0
# src/agents/streaming.py
# Purpose: Stream lifecycle manager — consumes kernel chunks and routes them
#          to UI panels with batched flushing.
#
# Owns:
#   - Panel open/close/finalize lifecycle (kind transitions).
#   - Chunk batching with configurable flush intervals.
#   - Raw log buffer assembly (raw_buffer_list for debug/telemetry).
#   - Dispatching TTS buffer to the on_tts_speak callback on kind switch.
#   - Live token-rate telemetry updates during the stream.
#
# Does NOT own:
#   - TTS content filtering (stream_filters.py: TTSContentFilter).
#   - Inline <think> tag reclassification (stream_filters.py: ThinkTagAbsorber).
#   - Tool-call extraction from text (tool_parser.py).
#   - Agent loop iteration or tool dispatch (agent_loop.py).

import time
from typing import Optional, Any, Callable
import asyncio

from src.core.schemas import KernelRequest
from src.kernel.kernel_adapter import KernelAdapter
from src.agents.stream_filters import TTSContentFilter, ThinkTagAbsorber


class StreamHandler:
    def __init__(
        self,
        kernel: KernelAdapter,
        citrine_model: str,
        context_window: int,
        on_stream_begin: Callable[[str, str, str], None],
        on_stream_chunk: Callable[[str], None],
        on_stream_finalize: Callable[[], None],
        on_status_change: Callable[[Optional[str], Optional[float]], None],
        on_tts_speak: Callable[[str], None],
        stream_flush_ms: int = 150,
        stream_telemetry_interval: int = 10,
    ):
        self.kernel = kernel
        self.citrine_model = citrine_model
        self.context_window = context_window
        self.on_stream_begin = on_stream_begin
        self.on_stream_chunk = on_stream_chunk
        self.on_stream_finalize = on_stream_finalize
        self.on_status_change = on_status_change
        self.on_tts_speak = on_tts_speak
        self.stream_flush_ms = stream_flush_ms
        self.stream_telemetry_interval = stream_telemetry_interval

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
        pending_text: str = ""
        pending_kind: Optional[str] = None
        tts_filter = TTSContentFilter()
        tts_buffer = ""

        def open_panel(kind: str) -> None:
            if kind == "thinking":
                title, style = "Thinking", "dim"
                self.on_status_change("Thinking", None)
            elif kind == "tool_call":
                title, style = "Preparing Tool", "yellow"
                self.on_status_change("Preparing Tool", None)
            else:
                title, style = self.citrine_model, "cyan"
                self.on_status_change("Generating", None)
            self.on_stream_begin(title, kind, style)

        def flush_pending() -> None:
            nonlocal pending_text, pending_kind, last_flush
            if pending_text and pending_kind is not None and pending_kind != "hidden":
                if pending_text:
                    self.on_stream_chunk(pending_text)
                pending_text = ""
            last_flush = time.monotonic()

        def dispatch_event(kind: str, text: str) -> None:
            """Route a (kind, text) event from the parser to the UI, batching chunks."""
            nonlocal current_kind, pending_text, pending_kind, last_flush
            nonlocal tts_buffer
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
                        self.on_tts_speak(tts_buffer)
                        tts_buffer = ""

                    if current_kind == "tool_call":
                        pending_text += "\n```"
                        flush_pending()

                    if current_kind is not None and current_kind != "hidden":
                        self.on_stream_finalize()

                    if kind != "hidden":
                        open_panel(kind)
                        if kind == "tool_call":
                            pending_text = "```json\n"
                    else:
                        self.on_status_change("Formatting Tool Call...", None)

                    current_kind = kind
                    pending_kind = kind

            if kind == "thinking":
                thinking_list.append(text)
            elif kind == "tool_call":
                pass  # tool_calls are extracted from raw text later, no need to save here
            elif kind == "agent":
                agent_list.append(text)

                # Toggle code block tracking so she doesn't read Python aloud.
                tts_buffer += tts_filter.filter(text)

            if kind != "hidden":
                pending_text += text
                now = time.monotonic()
                if (now - last_flush) * 1000 >= self.stream_flush_ms:
                    flush_pending()

        current_kind = None
        api_current_kind = None
        pending_kind = None
        think_absorber = ThinkTagAbsorber()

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
                    ui_kind, text = think_absorber.process(api_kind, text)

                    dispatch_event(ui_kind, text)
                else:
                    raw_buffer_list.append(str(chunk))

                # Live token-rate updates during the stream.
                if chunks_seen % self.stream_telemetry_interval == 0:
                    elapsed = time.monotonic() - start_time
                    if elapsed > 0:
                        tps = chunks_seen / elapsed if elapsed > 0 else 0.0
                        self.on_status_change(None, tps)

                await asyncio.sleep(0)

            # End of stream — flush.
            flush_pending()

            if tts_buffer.strip():
                self.on_tts_speak(tts_buffer)
                tts_buffer = ""

            if current_kind is not None and current_kind != "hidden":
                self.on_stream_finalize()

        except Exception as e:
            # If streaming fails partway through, finalize whatever's in the
            # panel so the UI doesn't get stuck.
            try:
                flush_pending()
                if current_kind is not None and current_kind != "hidden":
                    self.on_stream_finalize()
            except Exception:
                pass
                
            err_str = str(e)
            if "XML syntax error" in err_str or "unexpected response from Ollama" in err_str:
                import uuid
                telemetry_data = {
                    "tool_calls": [{
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {
                            "name": "system_parser",
                            "arguments": "{}"
                        },
                        "_citrine_error": f"[TOOL ERROR] LLM Backend aborted your generation due to malformed XML tool calling formatting: {err_str}"
                    }]
                }
            else:
                raise

        raw_tc = telemetry_data.pop("tool_calls", None) if telemetry_data else None
        tool_calls: list | None = raw_tc if isinstance(raw_tc, list) else None
        if current_kind == "thinking":
            raw_buffer_list.append("\n</think>\n")
        raw_buffer = "".join(raw_buffer_list)
        thinking_text = "".join(thinking_list)
        agent_text = "".join(agent_list)

        return raw_buffer, telemetry_data, tool_calls, thinking_text, agent_text
