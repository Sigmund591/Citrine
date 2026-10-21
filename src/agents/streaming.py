# Citrine
# src/agents/streaming.py
# Purpose: Stream lifecycle manager — consumes LLM chunks and routes them
#          to UI panels with batched flushing.
#

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from src.agents.interfaces import AgentUIBridge
from src.agents.llm_adapter import LLMAdapter
from src.audio.tts_filter import TTSContentFilter
from src.core.schemas import LLMRequest, ToolCall
from src.utils.llm_utils import estimate_tokens


@dataclass
class StreamBuffer:
    """Single owner for stream text reassembly.

    Keeps the raw, thinking, and agent-text slices in one place so the
    stream consumer does not have to reconstruct semantics from three
    independent lists.
    """

    raw_parts: list[str] = field(default_factory=list)
    thinking_parts: list[str] = field(default_factory=list)
    agent_parts: list[str] = field(default_factory=list)

    @property
    def raw_text(self) -> str:
        return "".join(self.raw_parts)

    @property
    def thinking_text(self) -> str:
        return "".join(self.thinking_parts)

    @property
    def agent_text(self) -> str:
        return "".join(self.agent_parts)

    def append(self, kind: str, text: str) -> None:
        """Record text in the appropriate semantic bucket.

        ``kind`` matches the LLM stream kinds: ``thinking``, ``agent``,
        ``tool_call``, or ``hidden``.
        """
        if kind == "thinking":
            self.thinking_parts.append(text)
        elif kind == "agent":
            self.agent_parts.append(text)
        # tool_call / hidden text is captured only in raw_text


class StreamHandler:
    def __init__(
        self,
        llm: LLMAdapter,
        ui: AgentUIBridge,
        citrine_model: str,
        on_tts_speak: Callable[[str], None] | None = None,
        stream_flush_ms: int = 150,
        stream_telemetry_interval: int = 10,
    ):
        self.llm = llm
        self.ui = ui
        self.citrine_model = citrine_model
        self.on_tts_speak = on_tts_speak
        self.stream_flush_ms = stream_flush_ms
        self.stream_telemetry_interval = stream_telemetry_interval

    async def stream_response(
        self, request: LLMRequest
    ) -> tuple[str, dict[str, Any], list[ToolCall] | None, str, str]:
        """
        Stream a response into the UI. Returns (raw_text, telemetry_dict, tool_calls, thinking_text, agent_text).

        Tool calls are parsed incrementally by LLMAdapter and returned at the end.

        Visual contract: emits sequential streaming panels per kind
        (thinking → agent → ...), finalizing each into the chat log as a
        complete Panel before opening the next.
        """

        buffer = StreamBuffer()
        telemetry_data: dict[str, Any] = {}
        current_kind: str | None = None
        chunks_seen = 0
        # Token-aware live rate: SSE chunk size varies wildly per backend
        # (Ollama ≈1 token/chunk, OpenRouter batches many tokens per delta),
        # so counting chunks under-reports tok/s on routers. Accumulate an
        # incremental estimate of streamed text instead.
        streamed_tokens = 0
        pending_token_text = ""
        start_time = time.monotonic()
        last_flush = start_time
        pending_text: str = ""
        pending_kind: str | None = None
        tts_filter = TTSContentFilter()
        tts_buffer = ""

        def open_panel(kind: str) -> None:
            if kind == "thinking":
                title, style = "Thinking", "dim"
                self.ui.update_status(state="Thinking")
            elif kind == "tool_call":
                title, style = "Preparing Tool", "yellow"
                self.ui.update_status(state="Preparing Tool")
            else:
                title, style = self.citrine_model, "cyan"
                self.ui.update_status(state="Generating")
            self.ui.stream_begin(title, kind=kind, style=style)

        def flush_pending() -> None:
            nonlocal pending_text, pending_kind, last_flush
            if pending_text and pending_kind is not None and pending_kind != "hidden":
                self.ui.stream_chunk(pending_text)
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

                    if current_kind == "agent":
                        tts_buffer += tts_filter.flush()
                        if tts_buffer.strip():
                            if self.on_tts_speak:
                                self.on_tts_speak(tts_buffer)
                            tts_buffer = ""

                    if current_kind == "tool_call":
                        pending_text += "\n```"
                        flush_pending()

                    if current_kind is not None and current_kind != "hidden":
                        self.ui.stream_finalize()

                    if kind != "hidden":
                        open_panel(kind)
                        if kind == "tool_call":
                            pending_text = "```json\n"
                    else:
                        self.ui.update_status(state="Formatting Tool Call...")

                    current_kind = kind
                    pending_kind = kind

            buffer.append(kind, text)
            if kind == "agent":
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

        try:
            async for chunk in self.llm.generate_stream(request):
                # generate_stream yields the telemetry dict as its final item.
                if isinstance(chunk, dict):
                    telemetry_data = chunk
                    continue
                if not chunk:
                    continue

                chunks_seen += 1

                if isinstance(chunk, tuple) and len(chunk) == 2:
                    api_kind, text = chunk
                    pending_token_text += text

                    # Reconstruct tags for the raw log buffer
                    if api_kind == "thinking":
                        if not buffer.thinking_parts:
                            buffer.raw_parts.append("<think>\n" + text)
                        else:
                            buffer.raw_parts.append(text)
                    else:
                        if api_current_kind == "thinking" and api_kind != "thinking":
                            buffer.raw_parts.append("\n</think>\n")
                        buffer.raw_parts.append(text)

                    api_current_kind = api_kind

                    # UI Presentation logic
                    dispatch_event(api_kind, text)
                else:
                    buffer.raw_parts.append(str(chunk))

                # Live token-rate updates during the stream.
                if chunks_seen % self.stream_telemetry_interval == 0:
                    if pending_token_text:
                        streamed_tokens += estimate_tokens(pending_token_text)
                        pending_token_text = ""
                    elapsed = time.monotonic() - start_time
                    if elapsed > 0 and streamed_tokens > 0:
                        tps = streamed_tokens / elapsed
                        self.ui.update_status(tps=tps)

                await asyncio.sleep(0)

            # End of stream — flush.
            flush_pending()

            tts_buffer += tts_filter.flush()
            if tts_buffer.strip() and self.on_tts_speak:
                self.on_tts_speak(tts_buffer)
                tts_buffer = ""

            if current_kind is not None and current_kind != "hidden":
                self.ui.stream_finalize()

        except Exception as e:
            # If streaming fails partway through, finalize whatever's in the
            # panel so the UI doesn't get stuck.
            try:
                flush_pending()
                if current_kind is not None and current_kind != "hidden":
                    self.ui.stream_finalize()
            except Exception:
                pass

            err_str = str(e)
            if "XML syntax error" in err_str or "unexpected response from Ollama" in err_str:
                import re
                import uuid

                # Extract the target tool name if specified by the backend error
                tool_match = re.search(r'invalid tool call arguments for ["\']([^"\']+)["\']', err_str)
                target_tool = (
                    tool_match.group(1)
                    if tool_match
                    else ("final_answer" if "final_answer" in err_str else "unknown")
                )

                if "invalid tool call arguments" in err_str or "unexpected end of JSON input" in err_str:
                    err_msg = (
                        f"[TOOL ERROR] LLM backend aborted tool call '{target_tool}' due to invalid JSON argument syntax "
                        f"(unexpected end of JSON or unescaped characters in code blocks)."
                    )
                    if target_tool == "final_answer":
                        err_msg += (
                            " To deliver your final answer without triggering backend JSON parsing errors, "
                            "you may output your final response directly as standard markdown text without wrapping it in a tool call."
                        )
                else:
                    err_msg = f"[TOOL ERROR] LLM backend aborted tool calling generation: {err_str}"

                telemetry_data = {
                    "tool_calls": [{
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {
                            "name": target_tool,
                            "arguments": "{}"
                        },
                        "_citrine_error": err_msg
                    }]
                }
            else:
                raise

        raw_tc = telemetry_data.pop("tool_calls", None) if telemetry_data else None
        tool_calls: list | None = raw_tc if isinstance(raw_tc, list) else None
        if current_kind == "thinking":
            buffer.raw_parts.append("\n</think>\n")

        if isinstance(telemetry_data, dict) and telemetry_data.get("finish_reason") == "length":
            self.ui.warn("Model response truncated: context window or max output tokens reached.")

        return buffer.raw_text, telemetry_data, tool_calls, buffer.thinking_text, buffer.agent_text
