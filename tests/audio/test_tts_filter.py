# Citrine
# tests/audio/test_tts_filter.py
# Purpose: Comprehensive unit tests for TTSContentFilter code-fence streaming and buffering.

from src.audio.tts_filter import TTSContentFilter


def test_clean_text_passes_through():
    """Prose with no code blocks or backticks streams untouched."""
    cf = TTSContentFilter()
    assert cf.filter("Hello world, this is a test.") == "Hello world, this is a test."
    assert cf.flush() == ""


def test_dropped_boundary_prose_fixed():
    """Prose sharing a chunk with opening and closing fences is preserved."""
    cf = TTSContentFilter()
    r1 = cf.filter("Here is the fix:\n```python\n")
    assert r1 == "Here is the fix:\n Code snippet provided. "
    assert cf.in_code_block is True

    r2 = cf.filter("print('inside code')\n")
    assert r2 == ""
    assert cf.in_code_block is True

    r3 = cf.filter("```\nLet me know if that works!")
    assert r3 == "\nLet me know if that works!"
    assert cf.in_code_block is False
    assert cf.flush() == ""


def test_split_backticks_across_chunks():
    """Backtick fences split across token boundaries are buffered and detected."""
    cf = TTSContentFilter()
    # Chunk 1 ends with 2 backticks
    r1 = cf.filter("Here is code: ``")
    assert r1 == "Here is code: "
    assert cf.in_code_block is False

    # Chunk 2 supplies the third backtick and language tag
    r2 = cf.filter("`python\nx = 1\n```")
    assert "Code snippet provided." in r2
    assert cf.in_code_block is False


def test_inline_code_backticks_flush():
    """Trailing backticks for inline code at stream end are flushed properly."""
    cf = TTSContentFilter()
    r1 = cf.filter("Use `var")
    assert r1 == "Use `var"

    r2 = cf.filter("`")
    # Single trailing backtick is buffered
    assert r2 == ""

    # flush emits buffered trailing backtick
    assert cf.flush() == "`"


def test_multiple_fences_in_single_chunk():
    """Multiple code fences in a single chunk are handled sequentially."""
    cf = TTSContentFilter()
    chunk = "Intro. ```python\ncode1\n``` Middle. ```js\ncode2\n``` Outro."
    res = cf.filter(chunk)
    assert "Intro." in res
    assert "Middle." in res
    assert "Outro." in res
    assert "code1" not in res
    assert "code2" not in res
    assert res.count("Code snippet provided.") == 2
    assert cf.in_code_block is False
