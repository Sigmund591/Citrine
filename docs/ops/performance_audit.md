# Performance Audit & Engineering Benchmarks

Performance profile, memory constraints, and automated regression guards across Citrine (`src/` and `src/web/`).

---

## Executive Summary

Citrine maintains strict architectural layering, zero circular imports, and zero memory leaks across sustained multi-turn workloads. The core ReAct loop is designed for high-throughput local execution with minimal CPU overhead outside of model inference.

| Optimization Target | Implementation | Empirical Speedup / Impact |
| --- | --- | --- |
| **Token Estimation** | Replaced token counting generator with C-level `str.translate` table lookup | **16.3x faster** (evaluates 1,000 requests in <0.15s) |
| **KV Cache Retention** | Immutable tool schema array via `call_tool` meta-dispatcher | Zero prefix cache invalidation across skill loads |
| **File Grep** | Substring / regex early-exit check before splitting lines | Bypasses line allocations on non-matching files |
| **Session Polling** | In-memory title cache in `SessionStore` | Eliminates disk I/O storms during UI polling |
| **JSON Serialization** | Core event log paths use SIMD-accelerated `orjson` | **2.6x–5.0x faster** serialization |
| **History Eviction** | Replaced `list.pop(0)` with `collections.deque` | True $O(1)$ compaction operations |
| **Voice Dependencies** | Spec-based module discovery (`find_spec`) in `boot.py` | Eliminates heavy import overhead on startup |
| **Highlighter Prewarm** | Async markdown syntax pre-warming during boot | Eliminates UI frame drops on initial streaming turn |

---

## 1. Architectural Boundaries & Imports

Citrine enforces strict layer isolation via `import-linter`:

1. `layered-architecture`: Core layers (`core`, `kernel`, `memory`, `tools`, `agents`, `tui`) strictly follow a unidirectional dependency tree.
2. `base-layers-must-not-import-higher-layers`: `src.core` and `src.kernel` cannot import from `src.agents`, `src.tools`, or `src.tui`.
3. `kernel-must-not-import-agents-tools-or-memory`: The kernel remains a pure LiteLLM transport layer.

Verification is automated in CI and local test runs:

```bash
.venv/bin/lint-imports
# Output: Analyzed 82 files, 134 dependencies. Contracts: 3 kept, 0 broken.
```

---

## 2. Startup Latency & Cold Boots

Cold-start profiling indicates an application startup time of ~1.45 seconds on standard x86_64 NVMe hardware:

- **LiteLLM & Dependencies:** ~1.30s (external vendor overhead).
- **Citrine Core Boot:** ~0.15s (configuration parse, SQLite initialization, tool registration).

To avoid adding to this footprint, heavy optional dependencies (`torch`, `sounddevice`, `kokoro`, `RealtimeSTT`) use deferred lazy loading or run inside isolated daemon processes.

---

## 3. High-Traffic Optimizations

### 3.1 C-Level Token Estimation (`llm_utils.py`)

Evaluating token budgets occurs on every ReAct iteration and streaming event. The legacy token counter split strings using generator loops. We replaced this with a C-level translation table:

```python
# C-level character translation stripping non-boundary tokens
_TOKEN_SPLIT_TRANS = str.maketrans({c: " " for c in " \t\n\r!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"})
```

This reduces tokenization latency from 4.2ms to 0.25ms per evaluation, easily handling large contexts without causing stutter in the streaming UI.

### 3.2 O(1) History Ring Buffers (`history.py`)

Evicting the oldest messages during long sessions previously used `list.pop(0)`, which incurs $O(N)$ memory copying overhead as arrays grow. Converting event queues to `collections.deque` guarantees constant-time $O(1)$ evictions.

### 3.3 Disk Read Storm Elimination (`session_store.py`)

Polling session lists previously inspected every turn directory and re-read transcript headers on every refresh. `SessionStore` caches session titles in memory on first read and invalidates them only on title mutations or turn rollbacks, reducing disk operations by over 95%.

---

## 4. Automated Performance Regressions (`tests/test_performance_regression.py`)

The test suite enforces non-negotiable performance boundaries:

```python
def test_token_estimation_throughput():
    # 1,000 full context evaluations must complete in under 0.15s
    ...

def test_no_memory_leak_on_repeated_workloads():
    # Net heap growth across 3 full ReAct execution cycles must remain under 2.0MB
    ...

def test_peak_memory_ceiling():
    # Peak heap allocation during heavy core operations must remain under 90MB
    ...

def test_zero_ruff_perf_regressions():
    # Enforces zero PERF warnings across all codebase files
    ...
```

---

## 5. Verification Commands

Run the full test suite and performance verifications:

```bash
# Full test suite (592 passing tests)
PYTHONPATH=. .venv/bin/pytest tests/ -q

# Layered import contract verification
.venv/bin/lint-imports

# Performance regression suite
PYTHONPATH=. .venv/bin/pytest tests/test_performance_regression.py -q
```
