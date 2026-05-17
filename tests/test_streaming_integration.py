"""
Integration test: simulate a streamed response and verify the parser + bridge
+ fake App produce the right sequence of (begin, chunk, finalize) events.
"""

import sys
import os
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if __name__ == '__main__':
    import types
    import importlib.util

    # Stub src package
    src_pkg = types.ModuleType('src')
    src_pkg.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src')]
    sys.modules['src'] = src_pkg

    # Stub llm_utils
    llm_utils_src = '''
import re

REASONING_TAGS = (
    ("<think>", "</think>"),
    ("<reasoning>", "</reasoning>"),
    ("<thought>", "</thought>"),
    ("[THINKING]", "[/THINKING]"),
    ("<|channel|>analysis<|message|>", "<|end|>"),
    ("<call_tool>", "</call_tool>"),
    ("<write_file", "</write_file>"),
    ("<patch_file", "</patch_file>"),
)

OPEN_TAGS = tuple(tag[0] for tag in REASONING_TAGS)
CLOSE_MAP = {tag[0]: tag[1] for tag in REASONING_TAGS}

_TAG_PATTERNS = [
    re.compile(rf"{re.escape(o)}(.*?){re.escape(c)}", flags=re.DOTALL | re.IGNORECASE)
    for o, c in REASONING_TAGS
]
'''
    llm_utils_mod = types.ModuleType('src.core.llm_utils')
    exec(llm_utils_src, llm_utils_mod.__dict__)
    sys.modules['src.core.llm_utils'] = llm_utils_mod

    # Load StreamTagParser
    spec = importlib.util.spec_from_file_location(
        'src.core.stream_parser',
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'core', 'stream_parser.py')
    )
    assert spec is not None
    sp_mod = importlib.util.module_from_spec(spec)
    sys.modules['src.core.stream_parser'] = sp_mod
    assert spec.loader is not None
    spec.loader.exec_module(sp_mod)
    StreamTagParser = sp_mod.StreamTagParser


# Fake UI bridge that records all calls in order.
class FakeUI:
    def __init__(self):
        self.events = []

    def stream_begin(self, title, kind="agent", style="cyan"):
        self.events.append(("BEGIN", kind, title))

    def stream_chunk(self, chunk):
        self.events.append(("CHUNK", chunk))

    def stream_finalize(self):
        self.events.append(("FINALIZE",))


# A simplified streaming runner that mirrors _stream_response logic.
def run_stream(ui, model_name, chunks, flush_ms=50):
    parser = StreamTagParser()
    current_kind = None
    last_flush = time.monotonic()
    pending_text = ""
    pending_kind = None

    def open_panel(kind):
        title = "Thinking" if kind == "thinking" else model_name
        style = "dim" if kind == "thinking" else "cyan"
        ui.stream_begin(title, kind=kind, style=style)

    def flush_pending():
        nonlocal pending_text, last_flush
        if pending_text and pending_kind is not None:
            ui.stream_chunk(pending_text)
            pending_text = ""
        last_flush = time.monotonic()

    def dispatch_event(kind, text):
        nonlocal current_kind, pending_text, pending_kind, last_flush
        if not text:
            return
        if kind != current_kind:
            flush_pending()
            if current_kind is not None:
                ui.stream_finalize()
            open_panel(kind)
            current_kind = kind
            pending_kind = kind
        pending_text += text
        now = time.monotonic()
        if (now - last_flush) * 1000 >= flush_ms:
            flush_pending()

    for chunk in chunks:
        for kind, text in parser.feed(chunk):
            dispatch_event(kind, text)
    for kind, text in parser.flush():
        dispatch_event(kind, text)
    flush_pending()
    if current_kind is not None:
        ui.stream_finalize()


def assert_event_sequence(name, events, expected_pattern):
    """expected_pattern is a list of (event_type, *expected_values) — values can be None for wildcard."""
    if len(events) != len(expected_pattern):
        print(f"  ✗ {name}: length mismatch (got {len(events)}, expected {len(expected_pattern)})")
        print(f"    events: {events}")
        return False
    for i, (actual, expected) in enumerate(zip(events, expected_pattern)):
        if actual[0] != expected[0]:
            print(f"  ✗ {name}: event {i} type mismatch (got {actual[0]}, expected {expected[0]})")
            return False
        for j, v in enumerate(expected[1:], 1):
            if v is not None and (j >= len(actual) or actual[j] != v):
                print(f"  ✗ {name}: event {i} arg {j} mismatch (got {actual[j] if j < len(actual) else 'MISSING'}, expected {v})")
                return False
    print(f"  ✓ {name}")
    return True


def assert_concat_chunks(name, events, expected_full_text_per_panel):
    """Verify that concatenating all CHUNK events between BEGIN/FINALIZE pairs matches expected."""
    panels = []
    current = None
    for ev in events:
        if ev[0] == "BEGIN":
            current = {"kind": ev[1], "text": ""}
        elif ev[0] == "CHUNK" and current is not None:
            current["text"] += ev[1]
        elif ev[0] == "FINALIZE" and current is not None:
            panels.append(current)
            current = None
    if len(panels) != len(expected_full_text_per_panel):
        print(f"  ✗ {name}: panel count mismatch (got {len(panels)}, expected {len(expected_full_text_per_panel)})")
        print(f"    panels: {panels}")
        return False
    for i, (actual, expected) in enumerate(zip(panels, expected_full_text_per_panel)):
        if actual["kind"] != expected[0] or actual["text"] != expected[1]:
            print(f"  ✗ {name}: panel {i} mismatch")
            print(f"    actual: {actual}")
            print(f"    expected: kind={expected[0]}, text={expected[1]!r}")
            return False
    print(f"  ✓ {name}")
    return True


    print("=== Streaming Integration Tests ===\n")
    fails = 0

    # 1. Plain agent text stream
    ui = FakeUI()
    run_stream(ui, "qwen3", ["Hello ", "world ", "this ", "is ", "the ", "answer."])
    fails += not assert_concat_chunks(
        "plain text stream produces single agent panel",
        ui.events,
        [("agent", "Hello world this is the answer.")]
    )

    # 2. Thinking then answer
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<think>", "let me ", "consider</think>", "Final ", "answer."])
    fails += not assert_concat_chunks(
        "thinking then agent produces two panels in order",
        ui.events,
        [("thinking", "let me consider"), ("agent", "Final answer.")]
    )

    # 3. Verify BEGIN/FINALIZE pairing is balanced
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<think>r</think>answer\n<think>r2</think>more"])
    begins = sum(1 for e in ui.events if e[0] == "BEGIN")
    finalizes = sum(1 for e in ui.events if e[0] == "FINALIZE")
    if begins == finalizes == 4:
        print(f"  ✓ BEGIN/FINALIZE pairs balanced for multi-panel stream ({begins} pairs)")
    else:
        print(f"  ✗ pair imbalance: {begins} BEGIN vs {finalizes} FINALIZE")
        fails += 1

    # 4. No trailing FINALIZE after empty stream
    ui = FakeUI()
    run_stream(ui, "qwen3", [])
    if ui.events == []:
        print("  ✓ empty stream produces no events")
    else:
        print(f"  ✗ empty stream produced events: {ui.events}")
        fails += 1

    # 5. Tag split across many small chunks still produces clean panels
    ui = FakeUI()
    run_stream(ui, "qwen3", list("pre\n<think>x</think>post"))
    fails += not assert_concat_chunks(
        "char-by-char chunking still produces clean panels",
        ui.events,
        [("agent", "pre\n"), ("thinking", "x"), ("agent", "post")]
    )

    # 6. Throttling: many chunks under flush threshold should still all arrive
    ui = FakeUI()
    run_stream(ui, "qwen3", ["a"] * 100, flush_ms=10000)  # huge flush window
    fails += not assert_concat_chunks(
        "long stream with no flush boundary still emits everything via final flush",
        ui.events,
        [("agent", "a" * 100)]
    )

    # 7. Stream ends mid-thinking — flush should still emit it
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<think>incomplete"])
    fails += not assert_concat_chunks(
        "stream ends inside thinking — content still emitted",
        ui.events,
        [("thinking", "incomplete")]
    )

    # 8. Stream that is JUST a partial tag prefix flushes as agent text
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<thi"])
    fails += not assert_concat_chunks(
        "partial tag prefix at EOF flushes as agent text",
        ui.events,
        [("agent", "<thi")]
    )

    # 9. Realistic Harmony-style stream
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<|channel|>analysis<|message|>", "reasoning here", "<|end|>", "Final answer."])
    fails += not assert_concat_chunks(
        "Harmony tag stream produces thinking + agent panels",
        ui.events,
        [("thinking", "reasoning here"), ("agent", "Final answer.")]
    )

    # 10. Verify ordering: every CHUNK must come after a BEGIN and before a FINALIZE
    ui = FakeUI()
    run_stream(ui, "qwen3", ["<think>x</think>y"])
    state = "closed"
    ordering_ok = True
    for ev in ui.events:
        if ev[0] == "BEGIN":
            if state != "closed":
                ordering_ok = False; break
            state = "open"
        elif ev[0] == "CHUNK":
            if state != "open":
                ordering_ok = False; break
        elif ev[0] == "FINALIZE":
            if state != "open":
                ordering_ok = False; break
            state = "closed"
    if ordering_ok and state == "closed":
        print("  ✓ event ordering invariant holds (BEGIN → CHUNK* → FINALIZE)")
    else:
        print(f"  ✗ event ordering broken: {ui.events}")
        fails += 1

    print()
    if fails == 0:
        print("=== ALL INTEGRATION TESTS PASS ===")
    else:
        print(f"=== {fails} TEST(S) FAILED ===")
        sys.exit(1)
