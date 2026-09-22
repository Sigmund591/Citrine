# Citrine v0.3.0
# tests/test_performance_regression.py
# Purpose: Guard against performance regressions, memory leaks, and PERF anti-patterns.

import asyncio
import gc
import shutil
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

from src.core.workspace import WorkspaceManager
from src.kernel.prompt_builder import PromptBuilder
from src.memory.memory_scribe import MemoryScribe
from src.agents.session_log import SessionLog
from src.utils.llm_utils import estimate_tokens


def _run_core_workload():
    """Executes a standard Citrine core cycle without external network calls."""
    # 1. Master prompt generation across modes
    builder = PromptBuilder()
    for mode in ("agent", "chat", "plan"):
        prompt = builder.build_master_index_prompt(
            workspace_root=ROOT,
            install_dir=ROOT,
            session_id="test-perf-session",
            active_mode=mode,
        )
        assert len(prompt) > 50

    # 2. Memory index scanning
    MemoryScribe.rebuild_memory_index(ROOT / ".citrine" / "memory", ["domain", "tools", "workflows"])

    # 3. Session log event serialization & context budgeting projection
    log = SessionLog()
    for i in range(50):
        log.append("user", f"Test message {i}", "2026-09-22 05:00:00", i)
        log.append("assistant", f"Response message {i} with metadata payload", "2026-09-22 05:00:01", i)
    req = log.to_request(
        system_content="You are Citrine",
        context_window=32768,
        reserve_tokens=4000,
    )
    assert len(req) > 0


def test_token_estimation_throughput():
    """Verify that token estimation maintains C-level throughput via str.translate.

    A regression from str.translate to a generator loop slows 1,000 calls from
    ~0.005s to ~0.08s+. This test fails if 1,000 evaluations exceed 0.15s.
    """
    sample_text = (
        "This is an automated performance regression check testing tokenizer speed. "
        "It includes punctuation, symbols: [!@#$%^&*()_+], and multi-line formatting.\n"
        "Ensuring fast per-message estimation across hundreds of turns."
    )

    t0 = time.perf_counter()
    for _ in range(1000):
        estimate_tokens(sample_text)
    duration = time.perf_counter() - t0

    assert duration < 0.15, (
        f"Token estimation throughput regressed: 1,000 calls took {duration:.3f}s (threshold: < 0.15s). "
        "Ensure src/utils/llm_utils.py uses the precomputed _DELETE_PUNCT_TABLE with str.translate."
    )


def test_no_memory_leak_on_repeated_workloads():
    """Verify that repeated core cycles do not leak memory over time."""
    # Warm up to populate module-level caches and imports
    _run_core_workload()
    gc.collect()

    tracemalloc.start()
    try:
        snap_before = tracemalloc.take_snapshot()

        # Run 3 consecutive cycles
        for _ in range(3):
            _run_core_workload()

        gc.collect()
        snap_after = tracemalloc.take_snapshot()

        stats = snap_after.compare_to(snap_before, "lineno")
        net_growth_bytes = sum(s.size_diff for s in stats if s.size_diff > 0)
        net_growth_mb = net_growth_bytes / (1024 * 1024)

        # Allow up to 2.0 MB of headroom for Python interpreter bookkeeping
        assert net_growth_mb < 2.0, (
            f"Memory leak detected: Core workload grew by {net_growth_mb:.2f} MB across 3 iterations "
            "(threshold: < 2.0 MB)."
        )
    finally:
        tracemalloc.stop()


def test_peak_memory_ceiling():
    """Verify that peak memory consumption during core operations remains well under budget."""
    gc.collect()
    tracemalloc.start()
    try:
        _run_core_workload()
        _, peak_bytes = tracemalloc.get_traced_memory()
        peak_mb = peak_bytes / (1024 * 1024)

        # Citrine core operations should stay well below 90 MB
        assert peak_mb < 90.0, (
            f"Peak memory exceeded ceiling: {peak_mb:.2f} MB consumed (threshold: < 90.0 MB)."
        )
    finally:
        tracemalloc.stop()


def test_zero_ruff_perf_regressions():
    """Verify that no PERF401/402 loop anti-patterns are reintroduced into the codebase."""
    # Locate ruff binary in virtual environment or PATH
    ruff_bin = ROOT / ".venv" / "bin" / "ruff"
    if not ruff_bin.exists():
        ruff_bin = shutil.which("ruff")

    if not ruff_bin:
        pytest.skip("ruff not installed in current environment")

    result = subprocess.run(
        [str(ruff_bin), "check", ".", "--select=PERF"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, (
        f"Ruff detected performance anti-patterns:\n{result.stdout}\n"
        "Ensure all list accumulations use list.extend or list comprehensions."
    )
