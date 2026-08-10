# Citrine v0.2.0
# src/audio/tts_filter.py
# Purpose: Stateful per-stream chunk filters for the TTS pipeline.
#
# Owns:
#   - TTSContentFilter: code-fence tracking across incremental chunks,
#     replacing code blocks with spoken announcements for TTS.
#
# Does NOT own:
#   - Panel management, chunk batching, or stream lifecycle (streaming.py).
#   - Post-hoc full-text TTS cleanup (tts_parser.py — different lifecycle).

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
