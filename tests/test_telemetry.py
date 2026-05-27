# Citrine v0.0.8
# tests/test_telemetry.py
# Version: 1
# Purpose: Verifies telemetry sidecar creation, append semantics, and failure isolation.
# Primary: TelemetryEmitter tests - Confirm JSONL event writes never break the active session.

import sys
import os
import json
import tempfile
import pytest
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.core.telemetry import TelemetryEmitter


def test_emit_creates_file():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("abc123", tmp)
        t.emit("SESSION_START", user_goal="test goal")
        t.stop()
        sidecar = Path(tmp) / "turn_abc123_telemetry.jsonl"
        assert sidecar.exists()


def test_emit_writes_valid_jsonl():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("abc123", tmp)
        t.emit("SESSION_START", user_goal="test goal")
        t.emit("CASPAR_START", iteration=1, template="caspar.jinja")
        t.emit("SESSION_END", final_stage="COMPLETED", iterations=0)
        t.stop()

        sidecar = Path(tmp) / "turn_abc123_telemetry.jsonl"
        lines = sidecar.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 3

        records = [json.loads(line) for line in lines]
        assert records[0]["event"] == "SESSION_START"
        assert records[1]["event"] == "CASPAR_START"
        assert records[2]["event"] == "SESSION_END"


def test_emit_record_structure():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("xyz", tmp)
        t.emit("MELCHIOR_PASS", iteration=2)
        t.stop()

        sidecar = Path(tmp) / "turn_xyz_telemetry.jsonl"
        record = json.loads(sidecar.read_text(encoding="utf-8").strip())
        assert record["turn_id"] == "xyz"
        assert "timestamp" in record
        assert record["data"]["iteration"] == 2


def test_emit_never_raises_on_bad_path():
    # Should log warning — must not crash the session
    t = TelemetryEmitter("test", "/nonexistent/path/that/cannot/exist")
    t.emit("SESSION_START")  # No exception should propagate
    t.stop()


def test_emit_appends_not_overwrites():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("seq", tmp)
        for i in range(5):
            t.emit("TICK", i=i)
        t.stop()

        sidecar = Path(tmp) / "turn_seq_telemetry.jsonl"
        lines = sidecar.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 5
        for i, line in enumerate(lines):
            assert json.loads(line)["data"]["i"] == i


# ---------------------------------------------------------------------------
# calculate_metrics
# ---------------------------------------------------------------------------

from src.core.telemetry import calculate_metrics


def test_calculate_metrics_basic():
    result = calculate_metrics(duration=2.0, prompt_tokens=100, completion_tokens=50, context_limit=4096)
    assert result["tps"] == 25.0
    assert result["context_filled_pct"] == pytest.approx(100 / 4096)


def test_calculate_metrics_zero_duration():
    result = calculate_metrics(duration=0, prompt_tokens=100, completion_tokens=50, context_limit=4096)
    assert result["tps"] == 0.0


def test_calculate_metrics_zero_context_limit():
    result = calculate_metrics(duration=2.0, prompt_tokens=100, completion_tokens=50, context_limit=0)
    assert result["context_filled_pct"] == 0.0


def test_calculate_metrics_zero_completion_tokens():
    result = calculate_metrics(duration=5.0, prompt_tokens=200, completion_tokens=0, context_limit=8192)
    assert result["tps"] == 0.0


# ---------------------------------------------------------------------------
# TelemetryEmitter — invalid event type
# ---------------------------------------------------------------------------

def test_emit_invalid_event_type_does_not_crash():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("inv", tmp)
        t.emit(42)        # type: ignore
        t.emit(None)      # type: ignore
        t.stop()
        # If a file was created it should be valid JSONL (or empty)
        sidecar = Path(tmp) / "turn_inv_telemetry.jsonl"
        if sidecar.exists():
            content = sidecar.read_text(encoding="utf-8").strip()
            for line in content.splitlines():
                json.loads(line)  # each written line must be valid JSON


def test_emit_no_data_field_when_no_kwargs():
    with tempfile.TemporaryDirectory() as tmp:
        t = TelemetryEmitter("nodata", tmp)
        t.emit("PLAIN_EVENT")
        t.stop()
        sidecar = Path(tmp) / "turn_nodata_telemetry.jsonl"
        record = json.loads(sidecar.read_text(encoding="utf-8").strip())
        assert record["event"] == "PLAIN_EVENT"
        assert "data" not in record

