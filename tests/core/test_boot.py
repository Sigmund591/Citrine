# Citrine v0.3.0
# tests/core/test_boot.py
# Purpose: Unit tests for boot routines and markdown prewarming.

from src.core.boot import (
    is_stt_available,
    prewarm_markdown_highlighters,
    sanitize_loggers,
)


def test_is_stt_available_returns_bool():
    result = is_stt_available()
    assert isinstance(result, bool)


def test_sanitize_loggers_runs_cleanly():
    sanitize_loggers()


def test_prewarm_markdown_highlighters_runs_cleanly():
    # Must run without raising any exceptions
    prewarm_markdown_highlighters()
