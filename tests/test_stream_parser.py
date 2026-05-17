"""Test StreamTagParser against tricky chunk-boundary cases."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if __name__ == '__main__':
    # Stub out src package since we only need llm_utils
    import types
    import importlib.util

    src_pkg = types.ModuleType('src')
    src_pkg.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src')]
    sys.modules['src'] = src_pkg

    # Load llm_utils
    llm_utils_src = '''
import re

REASONING_TAGS = (
    ("<think>", "</think>"),
    ("<reasoning>", "</reasoning>"),
    ("<thought>", "</thought>"),
    ("[THINKING]", "[/THINKING]"),
    ("<|channel|>analysis<|message|>", "<|end|>"),
    ("<call_tool>", "</call_tool>"),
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

    # Load stream_parser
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



def collect(parser, chunks):
    """Feed all chunks then flush; collect (kind, text) events, merging consecutive same-kind."""
    events = []
    for c in chunks:
        for kind, text in parser.feed(c):
            events.append((kind, text))
    for kind, text in parser.flush():
        events.append((kind, text))
    # Merge consecutive same-kind events for easier assertions
    merged = []
    for kind, text in events:
        if merged and merged[-1][0] == kind:
            merged[-1] = (kind, merged[-1][1] + text)
        else:
            merged.append((kind, text))
    return merged


def _run_check(name, chunks, expected):
    p = StreamTagParser()
    actual = collect(p, chunks)
    if actual == expected:
        print(f"  ✓ {name}")
        return True
    else:
        print(f"  ✗ {name}")
        print(f"    chunks:   {chunks}")
        print(f"    expected: {expected}")
        print(f"    actual:   {actual}")
        return False


    print("=== StreamTagParser Tests ===\n")
    fails = 0

    # 1. Trivial passthrough
    fails += not _run_check(
        "plain text, single chunk",
        ["hello world"],
        [("agent", "hello world")]
    )

    # 2. Single complete think block
    fails += not _run_check(
        "complete <think>...</think>",
        ["before \n<think>secret</think> after"],
        [("agent", "before \n"), ("thinking", "secret"), ("agent", " after")]
    )

    # 3. Tag split across chunks (open)
    fails += not _run_check(
        "open tag split: '<thi' + 'nk>'",
        ["before \n<thi", "nk>secret</think> after"],
        [("agent", "before \n"), ("thinking", "secret"), ("agent", " after")]
    )

    # 4. Tag split across chunks (close)
    fails += not _run_check(
        "close tag split: '</thi' + 'nk>'",
        ["\n<think>secret</thi", "nk> after"],
        [("agent", "\n"), ("thinking", "secret"), ("agent", " after")]
    )

    # 5. Tag split character-by-character (worst case)
    fails += not _run_check(
        "<think> split character by character",
        list("\n<think>x</think> bye"),
        [("agent", "\n"), ("thinking", "x"), ("agent", " bye")]
    )

    # 6. Tag split right at a single character boundary
    fails += not _run_check(
        "split between '<' and 'think>'",
        ["pre\n<", "think>inner</think>post"],
        [("agent", "pre\n"), ("thinking", "inner"), ("agent", "post")]
    )

    # 7. Multiple think blocks
    fails += not _run_check(
        "two thinking blocks separated by text",
        ["a\n<think>1</think>\nb\n<think>2</think>c"],
        [("agent", "a\n"), ("thinking", "1"), ("agent", "\nb\n"), ("thinking", "2"), ("agent", "c")]
    )

    # 8. Empty think block
    fails += not _run_check(
        "empty <think></think>",
        ["a\n<think></think>b"],
        [("agent", "a\n"), ("agent", "b")]
    )

    # 9. Stream ends mid-thinking
    fails += not _run_check(
        "stream ends inside thinking block",
        ["before\n<think>incomplete"],
        [("agent", "before\n"), ("thinking", "incomplete")]
    )

    # 10. Stream ends with potential-tag-prefix in buffer
    fails += not _run_check(
        "stream ends with '<thi' which never resolves",
        ["\nhello <thi"],
        [("agent", "\nhello <thi")]
    )

    # 11. Reasoning tag variant
    fails += not _run_check(
        "<reasoning> tag variant",
        ["pre\n<reasoning>r</reasoning>post"],
        [("agent", "pre\n"), ("thinking", "r"), ("agent", "post")]
    )

    # 12. Bracket-style tag variant
    fails += not _run_check(
        "[THINKING]...[/THINKING]",
        ["a\n[THINKING]b[/THINKING]c"],
        [("agent", "a\n"), ("thinking", "b"), ("agent", "c")]
    )

    # 13. Harmony channel tag (longest tag)
    fails += not _run_check(
        "<|channel|>analysis<|message|>...<|end|>",
        ["pre\n<|channel|>analysis<|message|>x<|end|>post"],
        [("agent", "pre\n"), ("thinking", "x"), ("agent", "post")]
    )

    # 14. Harmony tag split
    fails += not _run_check(
        "Harmony tag split mid-tag",
        ["pre\n<|chan", "nel|>analysis<|messa", "ge|>x<|en", "d|>post"],
        [("agent", "pre\n"), ("thinking", "x"), ("agent", "post")]
    )

    # 15. Text with '<' that's not a tag
    fails += not _run_check(
        "stray '<' that doesn't start a tag",
        ["x \n< y > z"],
        [("agent", "x \n< y > z")]
    )

    # 16. Chunks from a realistic stream
    fails += not _run_check(
        "realistic streaming",
        ["I'll ", "think ", "about ", "this.\n", "<think>", "the user ", "wants X", "</think>", "Here is ", "my answer."],
        [("agent", "I'll think about this.\n"), ("thinking", "the user wants X"), ("agent", "Here is my answer.")]
    )

    # 17. Tag at very start of stream
    fails += not _run_check(
        "stream starts with <think>",
        ["<think>r</think>answer"],
        [("thinking", "r"), ("agent", "answer")]
    )

    # 18. Tag at very end of stream
    fails += not _run_check(
        "stream ends with </think> and nothing after",
        ["before\n<think>r</think>"],
        [("agent", "before\n"), ("thinking", "r")]
    )

    # 19. False prefix that resolves to non-tag (e.g. '<a>' is not a tag)
    fails += not _run_check(
        "non-tag '<a>' should be agent text",
        ["x \n<a> y"],
        [("agent", "x \n<a> y")]
    )

    # 20. Mixed tag types in sequence
    fails += not _run_check(
        "<think> followed by <reasoning>",
        ["a\n<think>1</think>\nb\n<reasoning>2</reasoning>c"],
        [("agent", "a\n"), ("thinking", "1"), ("agent", "\nb\n"), ("thinking", "2"), ("agent", "c")]
    )

    # 21. Single-byte chunks for entire stream
    fails += not _run_check(
        "every character is its own chunk",
        list("a\n<think>bc</think>d"),
        [("agent", "a\n"), ("thinking", "bc"), ("agent", "d")]
    )

    # 22. Empty chunks should be ignored gracefully
    fails += not _run_check(
        "empty chunks interspersed",
        ["a\n", "", "<think>", "", "x", "</think>", "", "b"],
        [("agent", "a\n"), ("thinking", "x"), ("agent", "b")]
    )

    # 23. XML Tag Attributes 
    fails += not _run_check(
        "tag with attributes correctly splits and consumes",
        ["\n<call_tool name=\"foo\">args</call_tool>"],
        [("agent", "\n"), ("tool_call", "args")]
    )

    print()
    if fails == 0:
        print(f"=== ALL TESTS PASS ===")
    else:
        print(f"=== {fails} TEST(S) FAILED ===")
        sys.exit(1)
