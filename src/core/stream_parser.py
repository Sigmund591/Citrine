# Citrine v0.0.1
# src/core/stream_parser.py
# Version: 1
# Purpose: Incremental parser for <think>/<reasoning>/etc. tags arriving in chunks.
# Primary: StreamTagParser - emits typed (kind, text) events as a stream is consumed.

from typing import Iterator
from src.core.llm_utils import OPEN_TAGS, CLOSE_MAP


class StreamTagParser:
    """
    Incremental parser for reasoning tags that may span chunk boundaries.

    Consumes raw chunks from a model stream and yields fully-resolved
    (kind, text) tuples where kind is "agent" or "thinking". Holds back any
    suffix of the buffer that could be the start of a tag, so a chunk like
    "hello <thi" emits ('agent', 'hello ') and waits for the next chunk
    before deciding whether 'thi' is the start of '<think>' or just text.

    Supports all tag pairs registered in llm_utils. When opened
    with one tag form, only the matching close form will end the section.

    Usage:
        parser = StreamTagParser()
        for chunk in stream:
            for kind, text in parser.feed(chunk):
                ...
        for kind, text in parser.flush():
            ...
    """

    def __init__(self):
        self.buffer = ""
        self.in_tag = False
        self._current_open: str | None = None
        self._open_tags = OPEN_TAGS
        self._close_map = CLOSE_MAP
        self._line_start_at_buffer_start = True

    def _consume(self, count: int) -> str:
        consumed = self.buffer[:count]
        self.buffer = self.buffer[count:]
        if consumed:
            last_newline = consumed.rfind('\n')
            if last_newline != -1:
                self._line_start_at_buffer_start = all(c in ' \t' for c in consumed[last_newline+1:])
            else:
                if not all(c in ' \t' for c in consumed):
                    self._line_start_at_buffer_start = False
        return consumed

    def _is_at_line_start(self, index: int) -> bool:
        last_newline = self.buffer.rfind('\n', 0, index)
        if last_newline != -1:
            return all(c in ' \t' for c in self.buffer[last_newline+1:index])
        else:
            if self._line_start_at_buffer_start:
                return all(c in ' \t' for c in self.buffer[:index])
            return False

    def _get_kind(self, tag: str | None) -> str:
        if not tag:
            return "agent"
        if tag == "<call_tool>":
            return "tool_call"
        return "thinking"

    def _longest_pending_prefix(self, buffer: str, candidates: tuple[str, ...], check_line_start: bool = False) -> int:
        if not buffer or not candidates:
            return 0
        max_cand_len = max(len(c) for c in candidates)
        max_check = min(len(buffer), max_cand_len - 1)
        for length in range(max_check, 0, -1):
            tail = buffer[-length:]
            for cand in candidates:
                if len(tail) < len(cand) and cand.startswith(tail):
                    if check_line_start and cand == "<think>":
                        start_idx = len(buffer) - length
                        if not self._is_at_line_start(start_idx):
                            continue
                    return length
        return 0
    def feed(self, chunk: str) -> Iterator[tuple[str, str]]:
        if not chunk:
            return
        self.buffer += chunk

        while True:
            if self.in_tag and self._current_open is not None:
                close = self._close_map[self._current_open]
                idx = self.buffer.find(close)
                kind = self._get_kind(self._current_open)
                if idx >= 0:
                    yield (kind, self.buffer[:idx])
                    self._consume(idx + len(close))
                    self.in_tag = False
                    self._current_open = None
                    continue
                hold = self._longest_pending_prefix(self.buffer, (close,))
                emit_len = len(self.buffer) - hold
                if emit_len > 0:
                    yield (kind, self.buffer[:emit_len])
                    self._consume(emit_len)
                return

            earliest = -1
            which: str | None = None
            for tag in self._open_tags:
                search_start = 0
                is_xml = tag.startswith('<') and tag.endswith('>')
                base_tag = tag[:-1] if is_xml else tag
                
                while True:
                    i = self.buffer.find(base_tag, search_start)
                    if i == -1:
                        break
                    
                    # If it's XML, ensure it's either followed by space or >
                    if is_xml:
                        next_char_idx = i + len(base_tag)
                        if next_char_idx < len(self.buffer):
                            next_char = self.buffer[next_char_idx]
                            if next_char not in ' >':
                                search_start = i + 1
                                continue

                    if tag == "<think>" and not self._is_at_line_start(i):
                        search_start = i + 1
                        continue

                    if earliest == -1 or i < earliest:
                        earliest = i
                        which = tag
                    break

            if earliest >= 0 and which is not None:
                if which.startswith('<') and which.endswith('>'):
                    base_tag = which[:-1]
                    gt_idx = self.buffer.find('>', earliest + len(base_tag))
                    if gt_idx != -1:
                        consume_idx = gt_idx + 1
                    else:
                        if earliest > 0:
                            yield ("agent", self.buffer[:earliest])
                            self._consume(earliest)
                        return
                else:
                    consume_idx = earliest + len(which)
                    
                if earliest > 0:
                    yield ("agent", self.buffer[:earliest])
                self._consume(consume_idx)
                self.in_tag = True
                self._current_open = which
                continue

            hold = self._longest_pending_prefix(self.buffer, self._open_tags, check_line_start=True)
            emit_len = len(self.buffer) - hold
            if emit_len > 0:
                yield ("agent", self.buffer[:emit_len])
                self._consume(emit_len)
            return

    def flush(self) -> Iterator[tuple[str, str]]:
        if not self.buffer:
            return
        kind = self._get_kind(self._current_open) if self.in_tag else "agent"
        yield (kind, self.buffer)
        self.buffer = ""
        self.in_tag = False
        self._current_open = None
