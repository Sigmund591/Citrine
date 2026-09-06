# Citrine v0.3.0
# tests/agents/test_idle_gap.py
# Purpose: Regression tests for the environment-anchor idle-gap phrase
#          (_humanize_idle_gap). Models perceive elapsed time from token
#          volume (Token-Time Hypothesis, arXiv:2506.05790), which is blind to
#          tokenless idle gaps between turns; the anchor states the gap directly.

from datetime import datetime

from src.agents.turn_bootstrap import _humanize_idle_gap

NOW = datetime(2026, 7, 24, 14, 0, 0)  # naive local, matching event timestamps


def test_long_break_hours():
    assert _humanize_idle_gap("2026-07-24 10:00:00", NOW, 900) == "4 hours"


def test_minutes_singular_and_plural():
    assert _humanize_idle_gap("2026-07-24 13:44:00", NOW, 900) == "16 minutes"
    # Exactly threshold boundary (900s = 15 min) is included.
    assert _humanize_idle_gap("2026-07-24 13:45:00", NOW, 900) == "15 minutes"


def test_days():
    assert _humanize_idle_gap("2026-07-22 13:00:00", NOW, 900) == "2 days"


def test_below_threshold_returns_none():
    assert _humanize_idle_gap("2026-07-24 13:55:00", NOW, 900) is None  # 5 min


def test_zero_threshold_disables():
    assert _humanize_idle_gap("2026-07-24 10:00:00", NOW, 0) is None


def test_unparseable_timestamp_returns_none():
    assert _humanize_idle_gap("not-a-timestamp", NOW, 900) is None
    assert _humanize_idle_gap("", NOW, 900) is None
