# Citrine: Deferred Architecture & Session Postmortem

This document records the architectural alternatives, experimental prototypes, and rejected designs evaluated during the tool unification session (October 2026). It captures *what we decided not to do*, *why*, and the empirical findings that drove those choices.

---

## 1. The Pure-Shell Baseline Ablation (Armin Ronacher Model)

### The Concept

Armin Ronacher and several minimal-agent architectures propose stripping all domain-specific file tools (`read_file`, `write_file`, `grep`) in favor of a single tool: raw shell execution (`run_bash_command`) paired with OS-level sandboxing.

### What Was Evaluated

An isolated Git worktree was created on `experiment/shell-only-baseline` at `/mnt/970_Evo/Projects/Citrine-shell-only-prototype`. We ran the full Citrine benchmark suite against our smallest local model (`spark_x2.5_4b_citrine:latest`).

### Why We Did Not Adopt It

1. **Empirical Accuracy Drop:** On the pure-shell prototype, Spark 4B dropped from **100.0% to 89.8%** pass rate. The failures stemmed from:
   - **Path Resolution Errors:** Models confused workspace-relative paths with absolute paths and `./` prefixes inside shell commands (`cat ./config.yaml` vs `cat config.yaml`).
   - **Silent Command Failures:** Shell pipelines masked exit codes, preventing the ReAct loop from detecting errors and generating recovery nudges.
   - **URL Fetching Degradation:** Dropping `read_urls` in favor of `curl` led to unparsed raw HTML floods and SSRF boundary violations.
2. **The "Token Paradox" of `read_file`:**
   - Removing `read_file` saves ~125 tokens in the system prompt tool schema.
   - However, when the model runs `cat` in bash on a 500-line file, it dumps 3,000+ raw tokens into context in a single turn.
   - Citrine's `read_file` enforces **45/45 middle-truncation**, line numbers, and injected system prompt protection (`_is_system_prompt`). Dropping `read_file` saved negligible schema tokens while drastically increasing context consumption on realistic workloads.

### Current Disposition

The pure-shell branch (`experiment/shell-only-baseline`) remains in the repository as an ablation benchmark. `read_file` was retained as an immutable baseline tool.

---

## 2. Kernel-Level OS Sandboxing (Landlock, Bubblewrap, Containers)

### The Concept

If an agent relies primarily on shell execution, Python-level path checks (`check_path_protection`) are insufficient; kernel-level isolation is necessary to restrict filesystem mutations, network access, and process spawning.

### What Was Considered

- **Linux Landlock:** Restricting filesystem access via Landlock LSM rules directly from the Python runner.
- **Bubblewrap (`bwrap`):** Spawning commands inside unprivileged user namespaces with read-only root mounts and isolated `/tmp`.
- **MicroVMs / Docker:** Running the agent or its tool execution inside lightweight Firecracker or Docker sandboxes.

### Why We Did Not Build It in This Session

- Because we rejected the pure-shell model for baseline operations, file writes remain routed through Citrine's Python engine (`WorkspaceContext.resolve_for_write`, `check_path_protection`, `PROTECTED_READ_ONLY_DIRS`).
- Gated bash commands already pass through `ToolApprovalGate` (Human-in-the-Loop approval), where the operator inspects and authorizes every command before execution.
- Heavyweight containerization adds friction to local TUI and CLI developer workflows.

### Future Roadmap

When Citrine introduces an autonomous (non-HITL) execution mode, a lightweight `bwrap` or Landlock sandbox wrapper for `run_bash_command` should be prioritized.

---

## 3. Promoting `run_bash_command` to `DEFAULT_UNLOCKED_TOOLS`

### The Concept

Moving `run_bash_command` from the `terminal-ops` skill into the default startup allowlist (`DEFAULT_UNLOCKED_TOOLS`), making it immediately available on Turn 1 without loading a skill.

### Trade-Offs Evaluated

- **Pros:** Eliminates the 1-turn overhead of calling `load_skill("terminal-ops")` before running tests (`pytest`), linters, or git operations. HITL approval already intercepts `run_bash_command` unconditionally via `GATED_TOOLS`.
- **Cons:** Compact models (3B–9B) often default to shell workarounds (`sed -i`, `echo >>`, `cat`) instead of clean structured tools if bash is available in the root schema.

### Decision

**Kept skill-gated.** `DEFAULT_UNLOCKED_TOOLS` remains locked at **10 tools**. Terminal execution requires an explicit skill load (`terminal-ops` or `code-intelligence`), preserving Citrine's progressive disclosure contract and preventing small-model behavioral drift.

---

## 4. AST-Driven Structural Edits & Fuzzy Matching

### The Concept

Replacing exact string matching in file editing with:

1. **Tree-sitter / LibCST AST replacement:** Modifying function or class nodes by symbol name rather than text matching.
2. **Fuzzy / Whitespace-Tolerant Matching:** Tolerating indentation differences or minor line variations (e.g., Levenshtein distance or normalized whitespace comparison).

### Why We Did Not Adopt It

- **Determinism:** Exact substring matching (`target` or `old_str`) guarantees that edits only apply when the model has exact, current context of the target file.
- **Ambiguity Detection:** Citrine's `apply_edits_to_content` rejects non-unique matches (`[ERROR] Edit #N failed: Ambiguous match`). This forces the model to provide enough surrounding context lines to make the replacement unique, preventing accidental corruption.
- **Benchmark Performance:** Spark 4B achieved a **100% pass rate** using exact string replacement. The added complexity of AST parsers or fuzzy tolerances was unnecessary.

---

## 5. Cross-File Atomic Transactions

### The Concept

Extending `write_file` to support multi-file atomic transactions (e.g., modifying `interface.ts` and `service.ts` in a single tool call with all-or-nothing rollback across files).

### Why We Did Not Build It

- Citrine already provides transactionality at the **turn level** rather than the tool level:
  - `MemoryScribe` creates Git checkpoints before state transitions.
  - `rollback_turn_state()` cleanly reverts multi-file changes across the entire turn if an operation fails or the operator aborts.
- Multi-file arguments bloat the tool schema and complicate Human-in-the-Loop diff rendering in the Web UI and TUI.

---

## 6. `read_file` Refactoring & Pagination Merging

### The Concept

Unifying `read_file` with symbol outline navigation or adding configurable paging modes.

### Why We Did Not Change It

- `read_file` is the foundation of Citrine's **KV prefix cache stability**. Modifying its signature or return structure alters the prompt prefix across all turns.
- The 45/45 line truncation and total line count header (`[Lines 1-45 of 250 shown]`) work reliably across both small local models and large commercial frontier models.

---

## Summary of Decisions Made vs Deferred

| Topic | Evaluated Option | Final Decision | Rationale |
| :--- | :--- | :--- | :--- |
| **Tool Architecture** | Pure-shell baseline vs Unified file tools | **Unified file tools** | 100% vs 89.8% benchmark pass rate on Spark 4B; context blowout prevention. |
| **`multi_edit`** | Keep with backcompat vs Full purge | **Full purge (zero backcompat)** | Eliminated 185 schema tokens; zero users requiring legacy schemas; `write_file` handles all cases. |
| **`run_bash_command`** | Add to baseline allowlist vs Keep skill-gated | **Keep skill-gated** | Preserves progressive disclosure; prevents compact model shell drift. |
| **Sandboxing** | Kernel-level Landlock/bwrap vs Python guards + HITL | **Python guards + HITL** | Sufficient for paired/supervised coding; deferred kernel sandboxing to future autonomous mode. |
| **Edit Matching** | AST / Fuzzy matching vs Exact context matching | **Exact context matching** | Deterministic; prevents silent false-positives; scored 100% in evals. |
| **Transaction Scope** | Multi-file tool transactions vs Turn Git checkpoints | **Turn Git checkpoints** | Existing rollback engine (`rollback_turn_state`) already solves this at the turn boundary. |
