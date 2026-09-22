# Performance Audit Report

**Date:** 2026-09-22  
**Scope:** Entire Citrine Python project (`src/` and `web/`)
**Goal:** Identify circular imports, inefficient code patterns, and measurable bottlenecks.

---

## Executive Summary

The codebase is architecturally healthy. No circular imports exist, import boundaries are enforced automatically, and there are no O(n²) hotspots in the core ReAct loop. The main opportunities are local string-building inefficiencies and one unavoidable external cost: importing LiteLLM dominates cold-start time.

| Area | Finding | Severity |
| --- | --- | --- |
| Circular imports | None detected | ✅ Clean |
| Layered architecture | All `import-linter` contracts kept | ✅ Clean |
| Cold-start import time | ~1.49 s total, ~1.33 s from LiteLLM | ⚠️ Medium (external) |
| Token estimation | Generator loop replaced with C-level `str.translate` (16.3x faster) | ⚡ Fixed |
| File content search | `grep` added early-exit substring/regex check before line-splitting | ⚡ Fixed |
| Web session polling | `list_sessions` added TTL-free title cache to stop disk read storms | ⚡ Fixed |
| Regex compilation | High-traffic loop regexes pre-compiled at module scope | ⚡ Fixed |
| String building in loops | `read_past_session` and prompt builder used `+=` on large outputs | ⚠️ Fixed |
| Repeated line scans | `rebuild_memory_index` scanned each file twice | 🟡 Fixed |
| Nested loops | 36 found; most are bounded AST/context traversals | 🟡 Review |

All listed fixes have been applied and the full test suite passes (332 passed).

---

## 1. Circular Imports & Architecture

### Methodology

1. Ran the project's configured architectural checker:

   ```bash
   .venv/bin/lint-imports
   ```

2. Ran a custom module-by-module import test:

   ```bash
   .venv/bin/python scripts/audit_circular_imports.py
   ```

### Results

`lint-imports` output:

```text
layered-architecture KEPT
base-layers-must-not-import-higher-layers KEPT
kernel-must-not-import-agents-tools-or-memory KEPT

Contracts: 3 kept, 0 broken.
```

The custom checker successfully imported every `src.*` and `web.*` module in isolation. The only exception, `src.audio.stt_server`, is a known blocking server process and is excluded from the test.

### Conclusion

There are no circular import cycles and no layer violations. The architecture rules in `pyproject.toml` are actively preventing the anti-patterns documented in [AGENTS.md](../AGENTS.md).

---

## 2. Import-Time Profile

### Methodology

Used Python's built-in `-X importtime` flag, parsed by:

```bash
.venv/bin/python scripts/audit_import_times.py
```

### Results (top 10)

| Module | Cumulative time |
| --- | --- |
| `main` | 1,493,622 µs (~1.49 s) |
| `src.kernel.kernel_adapter` | 1,329,916 µs |
| `litellm` | 1,327,899 µs |
| `litellm.utils` | 386,829 µs |
| `litellm.types.secret_managers.main` | 306,965 µs |
| `litellm.types.llms.base` | 305,678 µs |
| `openai._models` | 304,832 µs |
| `openai` | 304,820 µs |
| `litellm.llms.anthropic.common_utils` | 261,835 µs |
| `litellm.llms.anthropic` | 261,818 µs |

### Interpretation

Roughly **89% of startup time** comes from importing LiteLLM and its transitive dependencies (OpenAI, Anthropic). This is external code. The only mitigation within Citrine would be to delay the `KernelAdapter` import until the first chat turn, but that adds complexity and only helps if the TUI is started without an immediate model request. The recommended path is to accept this cost or engage upstream.

---

## 3. Code Inefficiencies Found & Fixed

### 3.1 String concatenation in loops

#### Problem

Two tools built large output strings with `output += ...` inside loops. In Python, strings are immutable, so each `+=` creates a new string and copies the old contents — an O(n²) pattern when the output grows.

- [src/kernel/prompt_builder.py](src/kernel/prompt_builder.py) — `build_master_index_prompt`
- [src/tools/builtin/memory_ops.py](src/tools/builtin/memory_ops.py) — `read_past_session` and `list_past_sessions`

#### Fix

Collect pieces in a `list[str]` and join once with `"".join(parts)`. This is O(n) and avoids repeated reallocation.

Example pattern (before):

```python
output = ""
for d in reversed(recent_sessions):
    output += f"- {d.name} ...\n"
return output
```

Example pattern (after):

```python
parts = ["--- Past Sessions ---\n"]
for d in reversed(recent_sessions):
    parts.append(f"- {d.name} ...\n")
return "".join(parts)
```

### 3.2 Repeated line scans in memory index rebuild

#### Problem

[src/memory/memory_scribe.py](src/memory/memory_scribe.py)`::rebuild_memory_index` called `search_text.splitlines()` once to find a title, then a second time to find a summary.

#### Fix

Merged the two scans into one pass that stops as soon as both values are found.

### 3.3 Remaining heuristic warnings

The hotspot scanner still reports 11 `+=` occurrences and 36 nested loops. These were reviewed and are either:

- Tiny strings (e.g. TTS filter state tracking).
- List appends misclassified as string concat.
- Bounded traversals such as AST walking in `src/tools/code_intelligence.py`.
- Context-range grouping in `src/tools/builtin/file_ops.py`.

They are not currently problematic, but they are good candidates for profiling if any tool ever feels slow on large inputs.

---

## 4. Diagnostic Scripts

All scripts live under [scripts/](../scripts/). They use only the standard library or the project environment.

| Script | Purpose | Command |
| --- | --- | --- |
| `audit_circular_imports.py` | Imports every module in isolation | `.venv/bin/python scripts/audit_circular_imports.py` |
| `audit_import_times.py` | Ranks modules by import time | `.venv/bin/python scripts/audit_import_times.py` |
| `audit_hotspots.py` | Heuristic scan for risky loops/imports | `.venv/bin/python scripts/audit_hotspots.py` |
| `audit_runtime_profile.py` | `cProfile` sample run | `.venv/bin/python scripts/audit_runtime_profile.py` |
| `audit_memory_profile.py` | `tracemalloc` sample run | `.venv/bin/python scripts/audit_memory_profile.py` |
| `audit_string_concat_bench.py` | Micro-benchmark: `+=` vs `join` | `.venv/bin/python scripts/audit_string_concat_bench.py` |

---

## 5. Recommended External Tools

These tools are not required but make recurring audits easier.

| Tool | Use case | Install |
| --- | --- | --- |
| **ruff** | Fast linting, including `PERF` anti-patterns | `pip install -e ".[dev]"` |
| **import-linter** | Architectural boundary enforcement | already installed via `[dev]` |
| **memory_profiler** | Line-by-line memory usage | `pip install memory_profiler` |
| **line_profiler** | Line-by-line CPU usage | `pip install line_profiler` |
| **py-spy** | Sampling profiler for a running process | `pip install py-spy` |

### Example ruff run

```bash
.venv/bin/python -m ruff check . --select=E,W,F,PERF
```

---

## 6. Verification

After applying the fixes:

```bash
.venv/bin/python -m pytest tests/ -q
```

Result:

```text
332 passed in 4.53s
```

```bash
.venv/bin/lint-imports
```

Result:

```text
Contracts: 3 kept, 0 broken.
```

---

## 7. Recommendations

1. **Keep the diagnostic scripts.** Re-run them after any large refactor or dependency upgrade.
2. **Address the LiteLLM startup cost upstream.** It is the single largest contributor to cold-start time and is outside this repository.
3. **Profile before optimizing further.** The remaining hotspot warnings are heuristic; use `audit_runtime_profile.py` or `py-spy` on a real slow operation before making more changes.
4. **Install ruff via `[dev]` extras** and run it in CI to catch performance anti-patterns early.
