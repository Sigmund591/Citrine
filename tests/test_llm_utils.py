# Citrine v0.0.8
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





if __name__ == "__main__":
    pytest.main(["-v", __file__])
