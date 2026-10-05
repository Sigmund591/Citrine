# Performance Audit & Engineering Benchmarks

Performance profile, memory constraints, and regression guards across Citrine (`src/` and `src/web/`).

---

## Performance Highlights

Citrine maintains strict architectural layering, zero circular imports, and zero heap leaks across multi-turn sessions. The ReAct loop keeps CPU overhead negligible outside of raw model inference.

| Optimization Target | Implementation | Empirical Speedup / Impact |
| --- | --- | --- |
| **Token Estimation** | Sampled punctuation-density heuristic using C-level `str.translate` (first 2,000 chars) | 1,000 full-context evaluations in <0.15s (enforced by test) |
| **KV Cache Retention** | Immutable tool schema array via `call_tool` meta-dispatcher | Zero prefix cache invalidation across skill loads |
| **File Grep** | Substring / regex early-exit check before line splitting | Bypasses line allocations on non-matching files |
| **Session Polling** | In-memory title cache (`_SESSION_TITLE_CACHE` in `src/memory/session_store.py`) | Cuts redundant disk reads by over 95% |
| **JSON Serialization** | Core event log paths use SIMD-accelerated `orjson` | **2.6x–5.0x faster** serialization |
| **Voice Dependencies** | Spec-based module discovery (`find_spec`) in `boot.py` | Eliminates heavy import overhead on startup |
| **Highlighter Prewarm** | Async markdown syntax pre-warming during boot | Prevents frame drops on initial streaming turn |

---

## 1. Architectural Boundaries & Imports

Citrine enforces layer isolation with `import-linter`:

1. `layered-architecture`: Layers (`src.tui | src.web`, `src.agents`, `src.tools`, `src.memory | src.audio`, `src.intelligence`, `src.utils`, `src.core`) follow a strict unidirectional DAG. Each may import only from layers below it.
2. `base-layers-must-not-import-higher-layers`: `src.core` and `src.utils` cannot import from `src.tui`, `src.web`, `src.agents`, `src.memory`, `src.tools`, `src.audio`, or `src.intelligence`.

Verification runs in CI and local checks:

```bash
uv run lint-imports
# Expected: Contracts: 2 kept, 0 broken.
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

Token budget evaluation runs on every ReAct iteration and streaming event, so `estimate_tokens()` has to stay cheap. It samples at most the first 2,000 characters, strips punctuation with a precomputed `str.translate` table to measure density, and divides the full length by 3.0 chars per token for punctuation-dense text (code, JSON) or 4.0 for prose. No tokenizer is loaded and nothing is split into Python lists.

```python
_DELETE_PUNCT_TABLE = str.maketrans("", "", "".join(_DENSE_PUNCT))
punct_count = len(sample) - len(sample.translate(_DELETE_PUNCT_TABLE))
chars_per_token = 3.0 if punct_count / len(sample) > 0.12 else 4.0
```

`history.estimate_tokens()` wraps it per message and caches the result in `_tokens`, so repeated budget checks reuse the number.

### 3.2 Single-Pass Context Budgeting (`history.py`)

`manage_context_budget()` returns early when the payload fits, then hollows old tool results oldest-first and stops as soon as the total drops under budget. Phase 2 only runs if hollowing was not enough. It evicts from the front with `list.pop()`, which is $O(N)$ per removal, but eviction only fires when the window is already over budget.

### 3.3 Disk Read Storm Elimination (`session_store.py`)

Polling session lists previously inspected every turn directory and re-read transcript headers on every refresh. `list_disk_sessions()` now caches session titles in `_SESSION_TITLE_CACHE` on first read; `clear_session_title_cache()` invalidates it on title mutations and turn rollbacks.

---

## 4. Automated Performance Regressions (`tests/test_performance_regression.py`)

The file also tests `scripts/audit_hotspots.py` (loop-invariant detection) with synthetic sources.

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
    # Runs `ruff check . --select=PERF`; skipped when ruff is missing
    ...
```

---

## 5. Web UI Streaming (`src/web/frontend/tests/browser/`)

Measured with the browser benchmark harness against the pre-fix baseline (commit `5e6a1ad`, before chunk batching). The design behind each fix is in [Web Architecture §4.2](../ui/web_architecture.md#42-streaming-render-pipeline). All thresholds below are hard assertions in `npm test`.

| Metric | Before | After | Enforced ceiling |
| --- | --- | --- | --- |
| Reducer dispatches at 200 tok/s | 200/sec | 60/sec (frame-capped) | ≤ 1.15× frame rate |
| Allocations per simulated stream second (200 tok/s, 1-char chunks) | 2,800 | 1,240 (-55.7%) | < 1,500, and < 50% of unbatched |
| WS P99 latency at 250 tok/s, 1-char chunks | ~1,225 ms | ~5.4 ms | < 100 ms (max < 500 ms) |
| Markdown parse per tick at 10K+ chars | 18–25 ms (breach at ~18K chars) | 0.7–1.0 ms avg, 1.2 ms max | < 16.67 ms at 1K–10K chars |
| Open code fence parse cost | highlighted every tick | highlight deferred, ~75% saved | deferred < 70% of highlighted |
| Auto-scroll snap-backs at 150/180/250 tok/s | reproducible | 0 | `snapBackCount === 0` |
| Viewport shift while detached (200 growth ticks) | drifted | 0 px | 0 writes |

The GC benchmark counts allocations per *simulated* second. Wall-clock rates were noise on millisecond-scale loops.

Stream rates covered include the fast-provider tiers `TOKEN_RATES.FLASH` (750 tok/s) and `TOKEN_RATES.LPU` (1,000 tok/s), alongside the 100/150/180/250 tok/s runs. On the backend, burst-aware `tps` calibration keeps pre-buffered provider responses from reporting 20,000+ tok/s. See [The ReAct Loop](../core/react_loop.md#2-model-transport-adaptation--streaming-llm_adapterpy).

Run:

```bash
cd src/web/frontend
npm run test:bench   # benchmarks only
npm run test:ci      # tsc -b + full suite (includes benchmarks)
```

---

## 6. Verification Commands

```bash
# Full test suite
uv run pytest -q

# Layered import contract verification
uv run lint-imports

# Performance regression suite
uv run pytest tests/test_performance_regression.py -q
```
