# The Memory System

How Citrine persists, indexes, and retrieves context across sessions.

## Core Architecture

Citrine avoids heavy vector databases and hidden background summarizers. The memory subsystem relies on two disk layers, one SQLite full-text search database, and zero background worker processes.

Memory is strictly pull-based: the model searches for past context only when it actively chooses to.

| Level | Name | Scope | Storage | Tools to Access |
| :--- | :--- | :--- | :--- | :--- |
| **0** | Scratchpad | Current turn | System prompt injection | `update_scratchpad` |
| **1** | Session Timeline | Cross-session | SQLite FTS5 & `.citrine/sessions/` | `search_past_sessions`, `list_past_sessions`, `read_past_session` |
| **2** | Instant Memory | Persistent facts | `USER.md` profile & `plan.md` | User profile mutation tools, `plan` |

---

## Filesystem Layout

```text
.citrine/
├── config.yaml                     ← Main configuration
├── MASTER_INDEX.md                 ← Global registry of known workspaces
├── .sys_backup/
│   └── memory/USER.md              ← Copy of the profile taken before each mutation
├── memory/
│   ├── MEMORY.md                   ← Auto-generated index of curated knowledge
│   ├── USER.md                     ← Persistent user profile facts (max 4096 chars)
│   ├── citrine_memory.db           ← SQLite FTS5 database indexing past sessions
│   ├── domain/                     ← Curated domain playbooks (*.md)
│   ├── tools/                      ← Custom tool usage guides (*.md)
│   └── workflows/                  ← Step-by-step workflow SOPs (*.md)
├── sessions/
│   ├── 20260925_015858/            ← Session directory
│   │   ├── plan.md                 ← Active task plan
│   │   ├── scratchpad.md           ← Ephemeral scratchpad (wiped on session reset)
│   │   ├── session_raw.log         ← Raw model I/O logs
│   │   └── turns/                  ← Per-turn transcripts and tool outputs
│   │       └── turn_2026-09-25_015912_<turn_id>/
│   │           ├── turn.md
│   │           ├── chat_history.json
│   │           ├── Artifacts/
│   │           └── tool_results/   ← Large tool outputs (>12k chars)
└── logs/                           ← Application diagnostic logs
```

`USER.md` and `.sys_backup/` live in the Citrine install directory's `.citrine/`. Sessions, `MEMORY.md`, and `citrine_memory.db` live in the active workspace's `.citrine/`. When you run Citrine from its own checkout, both are the same folder.

---

## Level 0: Scratchpad & Prompt Layout

Before each turn starts, `PromptBuilder` compiles the active context.

To maximize KV cache reuse, static instructions sit at the top of the prompt. The slower-changing files (`FILE_TREE.md`, `MEMORY.md`, `USER.md`) and the session-stable `<environment>` block sit after them. Per-turn data (time, turn number, git state, scratchpad) rides on the user message instead, so `messages[0]` stays stable. See `prompt_architecture.md`.

- **`FILE_TREE.md`:** A live directory tree of the workspace, ignoring `.git`, `node_modules`, and build artifacts. Prevents the agent from burning tool calls exploring directories.
- **`MEMORY.md`:** A compact, compiled index of all markdown files in `.citrine/memory/`. If the agent recognizes a relevant topic, it calls `read_file` to load the full document.
- **`<scratchpad>`:** An ephemeral scratchpad populated via `update_scratchpad(content, mode)`. Supports four operational modes:
  - `append`: Appends a bullet point note to active scratchpad.
  - `replace`: Rewrites the entire scratchpad.
  - `clear`: Wipes the scratchpad.
  - `read`: Returns current scratchpad content without making edits.
  Notes are re-injected on every iteration. Modifying scratchpad belongs to `BUDGET_EXEMPT_TOOLS` and never counts toward the turn's tool budget.

---

## Level 1: Session Timeline & SQLite FTS5

Every interaction commits to disk to allow exact session restoration and historical search.

Each turn writes:

- `turn.md`: Human-readable summary of the turn.
- `chat_history.json`: Serialized event ledger required to recreate state.
- `tool_results/`: External disk storage for oversized tool returns (>12,000 characters).

### SQLite FTS5 Full-Text Search

Turns and generated artifacts are indexed into `citrine_memory.db`. When the agent loads the `session-recall` skill, it unlocks:

- `search_past_sessions(query)`: Full-text search with query sanitization.
- `list_past_sessions(limit)`: Chronological session overview.
- `read_past_session(offset, session_id)`: Detailed turn transcripts.

### FTS5 Query Resilience

The search pipeline protects against malformed SQLite queries:

- **Syntax Injection Defense:** Queries are sanitized against adversarial FTS5 syntax tokens (unbalanced quotes, unclosed brackets, wildcards, NEAR expressions).
- **Concurrency Locks:** Non-table SQLite operational exceptions (e.g. temporary database locks) return explicit diagnostic errors instead of silently degrading into false "unbuilt index" notices.
- **Input Validation:** Whitespace-only and empty queries return clean warnings without querying the database.

---

## Level 2: Instant Memory

Long-term facts the agent can mutate directly on disk.

### User Profile (`USER.md`)

Stores persistent developer preferences ("User prefers pytest over unittest", "Primary language is TypeScript").

- **Auto-Injection:** Injected into the system prompt on every turn.
- **Size Ceiling:** Hard-capped at 4,096 characters (`memory.user_profile_max_chars`) to prevent context bloat.
- **Snapshot Safety:** Every edit first copies the current file to `.citrine/.sys_backup/memory/USER.md` (`WorkspaceContext.backup_file()` in `src/core/workspace.py`).
- **Granular Mutation Tools:** The model does not need to rewrite the entire profile file to update a preference. Citrine provides atomic fact-level tools:
  - `manage_user_profile(action="add", fact=...)`: Appends a single new preference or factual entry.
  - `manage_user_profile(action="replace", old_text=..., new_fact=...)`: Replaces a specific entry matching a unique substring. Rejects with an error if matches are ambiguous.
  - `manage_user_profile(action="remove", old_text=...)`: Deletes an obsolete preference matching a unique substring.

### Task Plans (`plan.md`)

Multi-step engineering tasks write their execution plan to `plan.md` via the `plan(content)` tool. Writing the plan to disk prevents it from being dropped during context compaction turns.

- **Distinct from Scratchpad:** `plan.md` represents macro-level structural intent (3+ steps or research-then-act) that survives across turns. `scratchpad.md` is an intra-turn scratchpad for running hypotheses and intermediate findings.
- **Budget Exemption:** Both `plan` and `update_scratchpad` belong to `BUDGET_EXEMPT_TOOLS`, meaning planning and taking scratch notes never consume turn tool quotas.

---

## Workspace Turn Checkpointing & Rollback (`src/core/checkpoint.py`)

Citrine provides automated, Git-backed workspace snapshotting and zero-friction rollback via the `/undo` slash command and REST API.

```text
Turn Start
    │
    ▼
WorkspaceCheckpointManager.create_checkpoint()
    ├── Sets isolated GIT_INDEX_FILE (.git/citrine_checkpoint_{session_id})
    ├── Executes `git add -A` and `git write-tree`
    └── Records turn → tree_sha in checkpoints.json
    (HEAD, active branch, and user's .git/index remain completely untouched)

Rollback Invocation (/undo [turn] or REST rollback)
    │
    ▼
WorkspaceCheckpointManager.rollback_to_checkpoint()
    ├── Diffs current workspace against tree_sha via isolated index
    ├── Added files ('A'): unlinked; empty parent directories pruned
    ├── Modified/Deleted files ('M', 'D'): restored from tree_sha via `git checkout`
    └── Preserves .citrine/ internal directories entirely
```

### Key Safety Guarantees

1. **Private Index File:** Checkpointing sets a private `GIT_INDEX_FILE` environment variable. Citrine never creates git commits, never moves `HEAD`, and never touches the user's manual staging area.
2. **Deterministic Cleanup:** Rollback checks for newly created files, unlinks them, and prunes empty parent directories up to the workspace root.
3. **Internal Path Protection:** Rollback strictly ignores `.citrine/` so chat logs, checkpoints, and memory files are not clobbered when reverting code.
4. **Live & Offline Execution:** Rollback works inside active sessions via `CommandController` and `WebSession.rollback_turn()`, as well as on cold offline sessions via `src.web.session_store.rollback_session()`.

---

## Persistence Authorities & Single Sources of Truth

1. **Memory Indexing & Git Sync:** `MemoryScribe.sync_memory_file()` is the sole authority for `.citrine/memory/` layout, `MEMORY.md` index generation, and Git commits. File tools (`write_file`, `multi_edit`) delegate to `MemoryScribe` directly with zero subprocess coupling in `file_ops.py`.
2. **Turn Rollback & State Pruning:** `src/memory/rollback.py:rollback_turn_state` is the canonical engine for reverting git checkpoints, pruning turn folders, reserializing chat history, and clearing scratchpad across both TUI (`CommandController`) and Web (`src.web.session_store`).
3. **Session Persistence & Disk Cache:** `src.memory.session_store` is the sole authority for session disk persistence, metadata queries (`list_disk_sessions`), title caching (`_SESSION_TITLE_CACHE`), relative time calculations, and presentation snapshots across TUI (`SessionPanel`, `SessionController`) and Web. All session event ledgers conform to `PersistedSessionHistory` and `PersistedEvent` schemas. `migrate_persisted_events()` transparently normalizes legacy v1 flat-list session files into typed v2 events.
4. **Path Resolution:**
   - **Canonical Paths & Protection:** `src.core.paths` owns canonical roots (`INSTALL_DIR`, `WORKSPACE_ROOT`), session directory resolution (`get_session_dir()`, `get_sessions_dir()`), and standard ignore and protection sets (`IGNORED_PARTS`, `PROTECTED_READ_ONLY_DIRS`).
   - **Artifact Shim:** `src/memory/paths.py` serves strictly as an artifact and re-export shim, providing `get_scratchpad_path()` for scribe instances while delegating directory resolution directly to `src.core.paths`.
