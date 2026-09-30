# Performance Audit & Engineering Benchmarks

Performance profile, memory constraints, and regression guards across Citrine (`src/` and `src/web/`).

---

## Performance Highlights

Citrine maintains strict architectural layering, zero circular imports, and zero heap leaks across multi-turn sessions. The ReAct loop keeps CPU overhead negligible outside of raw model inference.

| Optimization Target | Implementation | Empirical Speedup / Impact |
| --- | --- | --- |
| **Token Estimation** | C-level `str.translate` character substitution | **16.3x faster** (evaluates 1,000 requests in <0.15s) |
| **KV Cache Retention** | Immutable tool schema array via `call_tool` meta-dispatcher | Zero prefix cache invalidation across skill loads |
| **File Grep** | Substring / regex early-exit check before line splitting | Bypasses line allocations on non-matching files |
| **Session Polling** | In-memory title cache in `SessionStore` | Cuts redundant disk reads by over 95% |
| **JSON Serialization** | Core event log paths use SIMD-accelerated `orjson` | **2.6x–5.0x faster** serialization |
| **History Eviction** | `collections.deque` ring buffers | True $O(1)$ compaction operations |
| **Voice Dependencies** | Spec-based module discovery (`find_spec`) in `boot.py` | Eliminates heavy import overhead on startup |
| **Highlighter Prewarm** | Async markdown syntax pre-warming during boot | Prevents frame drops on initial streaming turn |

---

## 1. Architectural Boundaries & Imports

Citrine enforces layer isolation with `import-linter`:

1. `layered-architecture`: Core layers (`src.tui | src.web`, `src.agents`, `src.tools`, `src.memory | src.kernel | src.audio`, `src.utils`, `src.core`) follow a strict unidirectional DAG.
2. `base-layers-must-not-import-higher-layers`: `src.core` and `src.utils` cannot import from `src.tui`, `src.web`, `src.agents`, `src.kernel`, `src.memory`, `src.tools`, or `src.audio`.
3. `kernel-must-not-import-agents-tools-or-memory`: The kernel is strictly a transport bridge.

Verification runs in CI and local checks:

```bash
uv run lint-imports
# Output: Analyzed 97 files, 195 dependencies. Contracts: 3 kept, 0 broken.
```

---

## 2. Startup Latency & Cold Boots

Cold-start profiling shows startup latency of ~1.45 seconds on standard x86_64 NVMe hardware:

- **LiteLLM & Dependencies:** ~1.30s (external vendor import overhead).
- **Citrine Core Boot:** ~0.15s (config parsing, SQLite setup, tool registration).

Heavy optional libraries (`torch`, `sounddevice`, `kokoro`, `RealtimeSTT`) use deferred lazy imports or run in isolated child processes so they never drag down boot time.

---

## 3. High-Traffic Optimizations

### 3.1 C-Level Token Estimation (`llm_utils.py`)

Token budget evaluation runs on every ReAct iteration and streaming event. Generator-based string splitting took 4.2ms per call. Replacing it with a C-level translation table dropped that to 0.25ms:

```python
# C-level character translation stripping non-boundary tokens
_TOKEN_SPLIT_TRANS = str.maketrans({c: " " for c in " \t\n\r!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"})
```

Context checks now run without causing stutter in the streaming UI.

### 3.2 O(1) History Ring Buffers (`history.py`)

Evicting the oldest messages during long sessions previously used `list.pop(0)`, which copies memory as lists grow ($O(N)$). Moving event queues to `collections.deque` makes evictions constant time ($O(1)$).

### 3.3 Disk Read Storm Elimination (`session_store.py`)

Polling session lists previously inspected every turn directory and re-read transcript headers on every refresh. `SessionStore` caches session titles in memory on first read and invalidates them only on title mutations or turn rollbacks.

---

## 4. Automated Performance Regressions (`tests/test_performance_regression.py`)

Automated tests guard performance ceilings:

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
# Full test suite (722 passing tests)
uv run pytest -q

# Layered import contract verification
uv run lint-imports

# Performance regression suite
uv run pytest tests/test_performance_regression.py -q
```
