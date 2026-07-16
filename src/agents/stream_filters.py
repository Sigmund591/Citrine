# Citrine v0.1.5
# src/agents/stream_filters.py
# Purpose: Stateful per-stream chunk filters for the streaming pipeline.
#
# Owns:
#   - TTSContentFilter: code-fence tracking across incremental chunks,
#     replacing code blocks with spoken announcements for TTS.
#   - ThinkTagAbsorber: reclassifying inline <think>/<think> tags that
#     leak into agent-kind chunks as thinking-kind content, plus the
#     tag-holdback buffer for partial `<` at chunk boundaries.
#
# Does NOT own:
#   - Panel management, chunk batching, or stream lifecycle (streaming.py).
#   - Post-hoc full-text TTS cleanup (tts_parser.py — different lifecycle).
#   - Raw log buffer assembly (streaming.py manages raw_buffer_list).

from dataclasses import dataclass


@dataclass
class TTSContentFilter:
    """Tracks code fences across streamed chunks and filters agent text for
    TTS. Code blocks are replaced with a spoken announcement instead of being
    read aloud verbatim."""

    in_code_block: bool = False

    def filter(self, text: str) -> str:
        """Return the text suitable for TTS from one streamed chunk.

        Fence markers (```) toggle code-block state; while inside a code
        block, chunk text is dropped from the TTS buffer entirely.
        """
        out = ""
        fence_count = text.count("```")
        if fence_count > 0:
            for _ in range(fence_count):
                if not self.in_code_block:
                    out += " Code snippet provided. "
                self.in_code_block = not self.in_code_block

        if not self.in_code_block and "```" not in text:
            out += text

        return out


@dataclass
class ThinkTagAbsorber:
    """Reclassifies inline <think>/</think> tags that leak into agent-kind
    chunks as thinking-kind content, so leaked reasoning never renders in the
    answer panel. Only agent-kind chunks are inspected; other kinds pass
    through unchanged."""

    force_thinking: bool = False
    tag_holdback: str = ""

    def process(self, kind: str, text: str) -> tuple[str, str]:
        """Returns (effective_kind, cleaned_text) for one streamed chunk."""
        if kind != "agent":
            return kind, text

        text_to_process = self.tag_holdback + text
        self.tag_holdback = ""

        if "<" in text_to_process:
            last_open = text_to_process.rfind("<")
            if ">" not in text_to_process[last_open:] and len(text_to_process) - last_open < 10:
                self.tag_holdback = text_to_process[last_open:]
                text_to_process = text_to_process[:last_open]

        if "<think>" in text_to_process:
            self.force_thinking = True
            text_to_process = text_to_process.replace("<think>", "").lstrip()
        if "</think>" in text_to_process:
            self.force_thinking = False
            text_to_process = text_to_process.replace("</think>", "").strip()

        effective_kind = "thinking" if self.force_thinking else kind
        return effective_kind, text_to_process
