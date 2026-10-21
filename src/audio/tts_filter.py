# Citrine
# src/audio/tts_filter.py
# Purpose: SSOT for stateful per-stream chunk code-fence filtering in the TTS pipeline.
#

from dataclasses import dataclass


@dataclass
class TTSContentFilter:
    """Tracks code fences across streamed chunks and filters agent text for
    TTS. Code blocks are replaced with a spoken announcement instead of being
    read aloud verbatim."""

    in_code_block: bool = False
    _tail: str = ""

    def filter(self, text: str) -> str:
        """Return the text suitable for TTS from one streamed chunk.

        Fence markers (```) toggle code-block state; while inside a code
        block, chunk text is dropped from the TTS buffer entirely. Preserves
        prose sharing a chunk with code fences and buffers split backticks
        across chunk boundaries.
        """
        buf = self._tail + text
        self._tail = ""

        # Hold back up to 2 trailing backticks in case a fence is split across chunks
        while buf.endswith("`") and not buf.endswith("```") and len(self._tail) < 2:
            self._tail = buf[-1] + self._tail
            buf = buf[:-1]

        parts = buf.split("```")
        out: list[str] = []
        for i, part in enumerate(parts):
            if i > 0:
                if not self.in_code_block:
                    out.append(" Code snippet provided. ")
                self.in_code_block = not self.in_code_block
            if not self.in_code_block and part:
                out.append(part)

        return "".join(out)

    def flush(self) -> str:
        """Flush any held-back text (e.g. trailing backticks) at stream completion."""
        tail = self._tail
        self._tail = ""
        if not self.in_code_block and tail:
            return tail
        return ""
