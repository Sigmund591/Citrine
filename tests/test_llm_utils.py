# Citrine v0.0.6
# tests/test_llm_utils.py
# Version: 1
# Purpose: Guards all llm_utils helpers against malformed and edge-case model output.

import pytest
from src.core import llm_utils





# ---------------------------------------------------------------------------
# strip_internal_tags
# ---------------------------------------------------------------------------

def test_strip_internal_tags_strips_think_block():
    text = "<think>thinking here</think>Actual output"
    assert llm_utils.strip_internal_tags(text) == "Actual output"



def test_strip_internal_tags_empty_string():
    assert llm_utils.strip_internal_tags("") == ""


def test_strip_internal_tags_no_artifacts_unchanged():
    text = "Plain response with no tags."
    assert llm_utils.strip_internal_tags(text) == text


# ---------------------------------------------------------------------------
# extract_thinking
# ---------------------------------------------------------------------------

def test_extract_thinking_returns_think_content_and_remainder():
    text = "<think>thinking here</think>Actual output"
    thinking, remaining = llm_utils.extract_thinking(text)
    assert thinking == "thinking here"
    assert remaining == "Actual output"


def test_extract_thinking_no_tags_returns_empty_thinking():
    thinking, remaining = llm_utils.extract_thinking("Plain text")
    assert thinking == ""
    assert remaining == "Plain text"



def test_extract_thinking_empty_string():
    thinking, remaining = llm_utils.extract_thinking("")
    assert thinking == ""
    assert remaining == ""


def test_extract_thinking_multiple_think_blocks():
    text = "<think>first</think>middle<think>second</think>end"
    thinking, remaining = llm_utils.extract_thinking(text)
    assert "first" in thinking
    assert "second" in thinking
    assert "middle" in remaining
    assert "end" in remaining


if __name__ == "__main__":
    pytest.main(["-v", __file__])
