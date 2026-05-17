# Citrine v0.0.1
# tests/test_dream_loop.py
# Version: 1
# Purpose: Verifies DreamLoop helper methods that do not require a live LLM.

import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from src.core.llm_utils import strip_markdown_wrappers


# ---------------------------------------------------------------------------
# Helpers — instantiate DreamLoop without a real KernelAdapter
# ---------------------------------------------------------------------------

def _make_dream_loop(tmp_path):
    """Return a DreamLoop with KernelAdapter mocked out."""
    mock_config = {
        "model_synthesizer": "test-model",
        "context_window": 4096,
        "memory": {"promotion_threshold": 10},
    }
    mock_kernel = MagicMock()
    mock_kernel.config = mock_config

    with patch("src.agents.dream_loop.KernelAdapter", return_value=mock_kernel):
        from src.agents.dream_loop import DreamLoop
        dl = DreamLoop(workspace_root=tmp_path)
    return dl


# ---------------------------------------------------------------------------
# strip_markdown_wrappers
# ---------------------------------------------------------------------------

def test_strip_markdown_wrappers_strips_markdown_fence(tmp_path):
    result = strip_markdown_wrappers("```markdown\nhello\n```")
    assert result == "hello"


def test_strip_markdown_wrappers_strips_plain_fence(tmp_path):
    result = strip_markdown_wrappers("```\nhello\n```")
    assert result == "hello"


def test_strip_markdown_wrappers_strips_only_leading_fence(tmp_path):
    result = strip_markdown_wrappers("```\nhello")
    assert result == "hello"


def test_strip_markdown_wrappers_strips_only_trailing_fence(tmp_path):
    # No leading fence, only trailing — trailing stripped
    result = strip_markdown_wrappers("hello\n```")
    assert result == "hello"


def test_strip_markdown_wrappers_no_fences_unchanged(tmp_path):
    text = "plain text with no fences"
    assert strip_markdown_wrappers(text) == text


def test_strip_markdown_wrappers_empty_string(tmp_path):
    assert strip_markdown_wrappers("") == ""


def test_strip_markdown_wrappers_only_fences(tmp_path):
    result = strip_markdown_wrappers("```\n```")
    assert result == ""


# ---------------------------------------------------------------------------
# get_promotion_candidates
# ---------------------------------------------------------------------------

def test_get_promotion_candidates_empty_when_no_staging_dirs(tmp_path):
    dl = _make_dream_loop(tmp_path)
    candidates = dl.get_promotion_candidates()
    assert candidates == []


def test_get_promotion_candidates_file_below_threshold_not_returned(tmp_path):
    dl = _make_dream_loop(tmp_path)
    # threshold = 10 lines; write a 5-line file
    tools_dir = tmp_path / ".citrine" / "memory" / "tools"
    tools_dir.mkdir(parents=True)
    (tools_dir / "small.md").write_text("\n".join(["line"] * 5), encoding="utf-8")
    assert dl.get_promotion_candidates() == []


def test_get_promotion_candidates_file_at_threshold_returned(tmp_path):
    dl = _make_dream_loop(tmp_path)
    tools_dir = tmp_path / ".citrine" / "memory" / "tools"
    tools_dir.mkdir(parents=True)
    (tools_dir / "big.md").write_text("\n".join(["line"] * 10), encoding="utf-8")
    candidates = dl.get_promotion_candidates()
    assert len(candidates) == 1
    assert candidates[0].name == "big.md"


def test_get_promotion_candidates_file_above_threshold_returned(tmp_path):
    dl = _make_dream_loop(tmp_path)
    domain_dir = tmp_path / ".citrine" / "memory" / "domain"
    domain_dir.mkdir(parents=True)
    (domain_dir / "large.md").write_text("\n".join(["x"] * 50), encoding="utf-8")
    candidates = dl.get_promotion_candidates()
    assert any(p.name == "large.md" for p in candidates)


def test_get_promotion_candidates_scans_both_staging_dirs(tmp_path):
    dl = _make_dream_loop(tmp_path)
    for subdir in ["tools", "domain"]:
        d = tmp_path / ".citrine" / "memory" / subdir
        d.mkdir(parents=True)
        (d / f"{subdir}.md").write_text("\n".join(["x"] * 20), encoding="utf-8")
    candidates = dl.get_promotion_candidates()
    names = {p.name for p in candidates}
    assert "tools.md" in names
    assert "domain.md" in names


def test_get_promotion_candidates_ignores_non_md_files(tmp_path):
    dl = _make_dream_loop(tmp_path)
    tools_dir = tmp_path / ".citrine" / "memory" / "tools"
    tools_dir.mkdir(parents=True)
    (tools_dir / "data.json").write_text('{"a": 1}\n' * 20, encoding="utf-8")
    assert dl.get_promotion_candidates() == []


if __name__ == "__main__":
    pytest.main(["-v", __file__])
