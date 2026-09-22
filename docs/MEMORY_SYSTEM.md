# The Memory System

> Citrine's cognitive persistence — how knowledge is stored, indexed, and recalled across sessions.

## Overview

Citrine's memory is deliberately lean: **two storage layers, one search database, zero background processes.** Every interaction leaves a deterministic trace on disk; recall is pull-based (the agent searches when it needs to) rather than push-based (nothing is silently injected into the context window).

| Level | Name | Scope | Mechanism | Persistence | Access Tools |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **0** | Working Memory | Per-iteration & Per-turn | Injected system prompt context: turn bootstrap (`<environment>`, `USER.md`) + live ReAct loop (`working_memory.md`) | Re-read every ReAct step; cleared on `/clear`/`/home` | Automatic injection, [`update_working_memory`](src/tools/builtin/working_memory_ops.py) |
| **1** | Session Timeline | Cross-session | [`MemoryScribe`](src/memory/memory_scribe.py) writes turns & artifacts to disk + SQLite FTS5 database ([`database.py`](src/memory/database.py)) | Session directory & `.citrine/memory/citrine_memory.db` | [`search_past_sessions`](src/tools/builtin/memory_ops.py), [`list_past_sessions`](src/tools/builtin/memory_ops.py), [`read_past_session`](src/tools/builtin/memory_ops.py) (unlocked on demand via `session-recall` skill) |
| **2** | Instant Memory | Cross-session | Atomic profile tools update `USER.md`; `plan` tool updates session `plan.md` | `.citrine/memory/USER.md` + `.citrine/sessions/{id}/plan.md` | Profile mutation tools (unlocked via `user-profile` skill), [`plan`](src/tools/builtin/memory_ops.py) (unlocked via `plan` skill) |

Consolidation is **deterministic and live**: [`MemoryScribe.rebuild_memory_index()`](src/memory/memory_scribe.py) runs on boot, immediately on tool writes to staging directories, at the conclusion of every turn, before prompt assembly on turn bootstrap, on demand via `/consolidate`, and on app exit. FTS tables are updated per-turn, so no indexing daemon is needed — no LLM calls, zero network overhead, and instant updates and shutdown.

---

## Filesystem Layout

```text
.citrine/
├── config.yaml                     ← Memory & session tunables (gitignored overrides)
├── MASTER_INDEX.md                 ← Global registry of known workspace roots
├── memory/
│   ├── MEMORY.md                   ← Semantic routing index of curated knowledge (auto-rebuilt)
│   ├── USER.md                     ← Persistent user profile facts (injected at L0)
│   ├── USER.md.bak                 ← Safety snapshot created before profile mutations
│   ├── citrine_memory.db           ← SQLite database (FTS5 virtual tables: turns_fts, artifacts_fts)
│   ├── domain/                     ← Curated domain knowledge concepts (*.md)
│   ├── tools/                      ← Curated tool knowledge concepts (*.md)
│   └── workflows/                  ← Curated workflow playbooks (*.md)
├── sessions/
│   ├── 20260701_015858/            ← Session ID (timestamp-based)
│   │   ├── plan.md                 ← Live session plan written via the `plan` tool
│   │   ├── working_memory.md       ← Iteration-scoped scratch notes (re-injected every ReAct step)
│   │   ├── session_raw.log         ← Raw asynchronous model I/O stream
│   │   └── turns/
│   │       └── turn_2026-07-01_0200_{uuid}/
│   │           ├── turn.md         ← Human-readable turn log (this turn only)
│   │           ├── chat_history.json ← Cumulative versioned SessionLog events (restoration source)
│   │           ├── tool_results/   ← Oversized tool outputs saved to disk by archive_if_large()
│   │           └── Artifacts/      ← Generated files and synthesized outputs from this turn
│   └── ...
├── prompts/
│   ├── identity.md                 ← Invariant base system prompt
│   └── os_prompts_config.yaml      ← Criteria & mode instructions (success_criteria, mode_chat, etc.)
├── .sys_backup/                    ← Timestamped safety backups of modified system files
└── logs/
    └── tui.log                     ← Diagnostic TUI log
```

---

## Level 0: System Prompt Working Memory

Every conversational turn begins with [`PromptBuilder.build_system_prompt()`](src/kernel/prompt_builder.py) assembling the working memory.

### Cache-Aware Assembly Order (Prefix-Cache Optimization)

To maximize prompt caching across modern LLM engines (Ollama, llama.cpp `cache_prompt: true`, Anthropic/OpenAI prompt cache), `PromptBuilder` structures content so that **invariant, static prefixes come first**, while **volatile and dynamic content is placed at the tail end**:

```text
┌─────────────────────────────────────────────────────────────────┐
│ 1. Base Identity (identity.md)                                  │ ◄── Pure Invariant (Pinned Prefix)
├─────────────────────────────────────────────────────────────────┤
│ 2. Required Context (Playbooks / Protocols)                     │ ◄── Stable Invariant
├─────────────────────────────────────────────────────────────────┤
│ 3. Success Criteria (from os_prompts_config.yaml)               │ ◄── Mode Criteria Invariant
├─────────────────────────────────────────────────────────────────┤
│ 4. FILE_TREE.md (Workspace directory tree, omitted in chat)     │ ◄── Volatile Context (Project State)
├─────────────────────────────────────────────────────────────────┤
│ 5. MEMORY.md (Curated memory routing table)                     │ ◄── Volatile Context (Curated Files)
├─────────────────────────────────────────────────────────────────┤
│ 6. USER.md (Persistent user facts & preferences)               │ ◄── Volatile Context (User Profile)
├─────────────────────────────────────────────────────────────────┤
│ 7. <environment> (Time, Turn, Gap, Tokens, Git)                 │ ◄── Dynamic Tail Anchor (Per-Turn)
├─────────────────────────────────────────────────────────────────┤
│ 8. Active Mode Block (mode_chat or mode_plan if active)         │ ◄── Dynamic Mode Tail
└─────────────────────────────────────────────────────────────────┘
```

### File Wrapping

Files injected into the working context are wrapped in `<system_file name="...">` XML tags:

```xml
<system_file name="FILE_TREE.md">
# LOCAL PROJECT FILE TREE
...
</system_file>
```

This establishes clean document boundaries, preventing prompt confusion or content bleeding between files.

### `FILE_TREE.md` — The Workspace Map

Generated by `WorkspaceManager.generate_local_index()` at startup. It traverses the active workspace root while excluding ignored directories (`.git`, `node_modules`, `.citrine`, `__pycache__`, `.venv`, etc.) to provide an immediate spatial map of project files without consuming search iterations. `AGENTS.md` is included in the tree so the agent can discover its operational rulebook (while write tools enforce read-only immutability). In `chat` mode, `FILE_TREE.md` is omitted to minimize token overhead.

### `MEMORY.md` — The Curated Memory Routing Table (OKF)

A semantic index of curated markdown concepts located in `.citrine/memory/{domain,tools,workflows}/`. Curated memory files conform to **Google's Open Knowledge Format (OKF)** specification:

```markdown
---
type: Model Landscape                    # REQUIRED (OKF §9)
title: Local Model Landscape (Under 12B) # Recommended
description: Gemma 4 12B, Qwen3.5 9B...  # Recommended (used for index summaries)
tags: [models, local-llm, benchmarks]    # Optional
timestamp: 2026-08-15T00:00:00Z          # Optional
---
```

#### Deterministic Index Generation

[`MemoryScribe.rebuild_memory_index()`](src/memory/memory_scribe.py) scans configured staging directories (default `["domain", "tools", "workflows"]`) and parses YAML frontmatter using [`MemoryScribe.parse_frontmatter()`](src/memory/memory_scribe.py).

For OKF documents, it renders typed badges, titles, descriptions, and tag lists:

```markdown
- **`.citrine/memory/domain/sales_pipeline.md`** `[Dataset]` — Sales Pipeline
  _Core sales dataset containing transactions._
  `tags: [sales, bq]`
```

For legacy Markdown files without frontmatter, it extracts the first `# Heading` for the title and the first non-heading, non-separator line (truncated to 120 characters) for the description.

#### OKF Conformance Validation

[`MemoryScribe.validate_okf_conformance()`](src/memory/memory_scribe.py) programmatically audits memory files across staging directories. Per OKF §9, every concept file must include parseable frontmatter and a non-empty `type` field. It returns a structured conformance report with individual file statuses and overall conformance rate.

---

## Level 1: Session Timeline

[`MemoryScribe`](src/memory/memory_scribe.py) manages structured session persistence on disk and inside SQLite. Sessions are created lazily upon the first user submission so idle application boots leave no empty directories.

### Per-Turn File Artifacts

Every turn executed by the ReAct engine produces:

| File | Location | Contents | Purpose |
| :--- | :--- | :--- | :--- |
| `turn.md` | `turns/turn_*/` | Only events from *this* turn formatted as human-readable Markdown | Human inspection, debugging, and audit trails |
| `chat_history.json` | `turns/turn_*/` | Cumulative `SessionLog` event ledger (`user`, `assistant`, `tool`, `notice`) | Exact session state restoration across restarts |
| `session_raw.log` | `sessions/{id}/` | Raw streaming model I/O chunks and tool payloads | Protocol diagnostics and parser verification |
| `tool_results/` | `turns/turn_*/` | Full contents of oversized tool outputs saved by `archive_if_large()` | Preventing context window bloat while preserving data |
| `Artifacts/` | `turns/turn_*/` | Output files synthesized during the turn | Staging deliverables and turn artifacts |

### SQLite FTS5 Full-Text Search Database ([`database.py`](src/memory/database.py))

All turns and generated artifacts are indexed inside `.citrine/memory/citrine_memory.db`:

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
    turn_id, timestamp, user_goal, chat_history
);

CREATE VIRTUAL TABLE IF NOT EXISTS artifacts_fts USING fts5(
    path, category, content
);
```

Connection settings use `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, and `PRAGMA foreign_keys=ON;` for robust multi-threaded read/write performance.

Whenever `write_turn()` or `write_artifact()` executes, records are inserted immediately. There is no background indexing daemon or asynchronous cron process — the index is always fresh.

### Past Session Tool Suite ([`memory_ops.py`](src/tools/builtin/memory_ops.py))

To preserve prompt attention during routine editing, the agent accesses historical sessions only when explicitly needed by loading the **`session-recall`** skill (`load_skill("session-recall")`), which unlocks three dedicated tools:

1. **[`search_past_sessions(query)`](src/tools/builtin/memory_ops.py)**:
   Performs a full-text search against `turns_fts` using SQLite's BM25 ranking and returns bracket-delimited match snippets:

   ```sql
   SELECT turn_id, timestamp, snippet(turns_fts, -1, '[', ']', '...', 64) as snippet
   FROM turns_fts WHERE turns_fts MATCH ? ORDER BY rank LIMIT ?;
   ```

   The result count is bounded by `memory.session_search_limit` (default: 5).

2. **[`list_past_sessions(limit)`](src/tools/builtin/memory_ops.py)**:
   Enumerates previous session directories, returning their session IDs, turn counts, and prompt titles. It is strictly blind to the active session (`current_session_id`) to prevent self-referential loop confusion.

3. **[`read_past_session(offset, session_id)`](src/tools/builtin/memory_ops.py)**:
   Retrieves the conversational turns, `plan.md` (if one was created), and artifact paths from a specific previous session, bounded by `agent.max_tool_result_chars`.

---

## Level 2: Instant Memory

Level 2 memory consists of two tool-mediated stores designed for immediate cross-turn and cross-session persistence without relying on conversational history retention.

### User Profile Facts (`USER.md`)

Located at `.citrine/memory/USER.md`, this file maintains enduring user facts, preferences, and project-specific instructions (e.g. "User prefers pytest over unittest"). It is directly injected into the system prompt working memory on every turn under `<system_file name="USER.md">`.

Reading the profile incurs zero tool calls. When the agent needs to record or mutate facts, it loads the **`user-profile`** skill (`load_skill("user-profile")`), which unlocks three atomic tools in [`src/tools/builtin/memory_ops.py`](src/tools/builtin/memory_ops.py):

- **`add_user_profile_fact(fact)`**: Appends a new fact to `USER.md`.
- **`replace_user_profile_fact(old_text, new_fact)`**: Matches an existing fact by substring and replaces it. Fails if the substring is ambiguous or not found.
- **`remove_user_profile_fact(old_text)`**: Removes an existing fact by unique substring match.

#### Safety & Budget Guardrails

- **Character Cap**: Enforced by `memory.user_profile_max_chars` (default: 4096 characters). If an edit would exceed this cap, the mutation is rejected with an error instructing the agent to consolidate redundant facts using `replace_user_profile_fact`.
- **Automatic Backups**: Prior to modifying `USER.md`, Citrine invokes `WorkspaceManager.backup_file()`, storing a timestamped copy in `.citrine/.sys_backup/` and `.citrine/memory/USER.md.bak`.

### Live Task Plan (`plan.md`)

Managed via the **[`plan(content)`](src/tools/builtin/memory_ops.py)** tool (unlocked via the **`plan`** or **`writing-plans`** skill). For complex multi-step tasks (3+ file modifications or research-then-act pipelines), the agent writes its planned approach to `.citrine/sessions/{session_id}/plan.md` (routed canonically via `WorkspaceContext.get_session_dir()`).

- **Context Preservation**: Prose plans narrated directly in chat messages risk eviction or truncation during Phase 1/Phase 2 context window budget compression. By writing to `plan.md`, the plan remains permanently stored on disk and can be retrieved via `read_past_session`.
- **Mode Integration**: In `plan` mode, the agent's instructions explicitly enforce maintaining and executing from `plan.md`.

### Per-Iteration Working Memory (`working_memory.md`)

Managed via the **[`update_working_memory(content, mode)`](src/tools/builtin/working_memory_ops.py)** tool. Stored at `.citrine/sessions/{session_id}/working_memory.md` (routed canonically via `WorkspaceContext.get_session_dir()`).

- **Per-Iteration Injection**: Unlike `plan.md` (which persists across sessions and is read on demand) or `<environment>` (kernel telemetry injected once at turn start), `working_memory.md` is re-read and re-injected within `<working_memory>` tags on **every ReAct iteration**.
- **Ephemeral Scratchpad**: Within a session, the model tracks evolving hypotheses, ruled-out options, and intermediate results. Cleared automatically upon `/clear` or `/home`.
- **Budget Exemption**: Calls to `update_working_memory` (and `plan`) are exempt from the 15-tool `turn_tool_budget`, allowing the agent to formulate and revise hypotheses without consuming action quota.

---

## Deterministic Consolidation Pipeline

Consolidation in Citrine is entirely deterministic, continuous, and free of background workers:

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│                      DETERMINISTIC CONSOLIDATION SITES                       │
├──────────────────────────┬───────────────────────────────────────────────────┤
│ 1. Boot Initializer      │ MemoryScribe.initialize() on startup              │
│ 2. Tool Modifications    │ file_ops._maybe_commit_memory on file writes/edits │
│ 3. Turn Conclusion       │ Orchestrator loop finally block after write_turn  │
│ 4. Turn Bootstrap        │ turn_bootstrap.py pre-turn setup                  │
│ 5. User Slash Command    │ /consolidate or /cons in the TUI or Web UI        │
│ 6. Application Teardown  │ MemoryScribe.consolidate() on graceful exit       │
└──────────────────────────┴───────────────────────────────────────────────────┘
```

### Zero-Daemon Architecture

```python
def consolidate(self) -> None:
    """Deterministic exit-time consolidation: rebuild the MEMORY.md index."""
    self.rebuild_index()
```

- **No LLM Summarization at Exit**: Exit consolidation never calls an LLM to generate summaries. It deterministically reads YAML frontmatter and builds a verified table of contents.
- **Immediate Rebuild on Write**: When file tools write or edit documents under `.citrine/memory/`, `file_ops._maybe_commit_memory()` rebuilds `MEMORY.md` immediately, ensuring real-time visibility without restarting the application.
- **Optional Git Versioning**: If `memory.git_versioning: true` is set in `.citrine/config.yaml`, changes to `.citrine/memory/` are committed to local Git history automatically.
- **Instantaneous Shutdown**: Because `turns_fts` and `artifacts_fts` are updated incrementally on each turn, shutting down the application is instant — queues drain, file descriptors close, and no background indexing processes need to be killed.

---

## Common Pitfalls

1. **Placing memory files outside staging directories**: Files placed directly in `.citrine/memory/` (other than `USER.md` and `MEMORY.md`) are not indexed. Always put curated concepts in `.citrine/memory/{domain,tools,workflows}/`.
2. **Missing OKF `type` in frontmatter**: Documents lacking a `type` field will not receive badge annotations in `MEMORY.md` and will be flagged by `validate_okf_conformance()`.
3. **Exceeding `user_profile_max_chars`**: Do not dump arbitrary text into `USER.md`. Keep entries concise, objective, and atomic.
4. **Expecting automatic memory injection**: Beyond `USER.md` and `MEMORY.md` index routing, Citrine does not auto-inject domain concept contents into turns. The agent must explicitly call `read_file` on matching documents discovered in `MEMORY.md`.
