# Memory, Semantic Auto-Injection & Background Daemons

Citrine features a multi-tiered memory architecture designed to persist context and consolidate domain knowledge across multiple interactive sessions without causing context bloat.

---

## 1. Git-Versioned Semantic Memory Repository

All permanent knowledge accumulated by Citrine is stored under a dedicated local memory directory:
`.citrine/memory/`

This folder operates as a fully decoupled, nested Git repository. By maintaining Git versioning over the cognitive state files:

1. Every time Citrine learns a new fact, updates a tool outline, or logs a consolidated skill, the system automatically performs an atomic git commit (e.g. `Auto-memory: write tools/patch_file.md`).
2. This creates a fully auditable, step-by-step timeline of the model's cognitive growth.
3. You can inspect changes, track exactly what knowledge was gained in a specific session, or safely revert/re-branch memory files if the model accumulates hallucinated or conflicting rules.

---

## 2. Memory Organization (Levels 1 to 3)

The memory system is structured hierarchically to control what context enters the LLM's active prompt:

* **Level 1: Ephemeral Scratchpad (Short-Term Memory)**
  * A scratchpad summarizing the active goals, findings, and current sub-tasks is automatically generated when the session is closed via `/exit`.
  * This is saved into the transient session workspace and can be queried in future sessions.
* **Level 2: Hierarchical Profile & General Memory**
  * `INDEX.md`: Maps out the structure of the active workspace.
  * `USER.md`: Stores consolidated preferences, interaction styles, and credentials safely.
  * `general.md`: Stores general facts about the Python/bash environments, library preferences, and recurrent commands.
  * `tools/`, `domain/`, and `workflows/`: Folders containing specific Markdown summaries about tool behavior, domain-specific engineering standards, and workflow protocols.
* **Level 3: Live Semantic Auto-Injection**
  * To prevent the LLM's prompt from becoming saturated with hundreds of pages of past session notes, Citrine uses **Semantic Retrieval**.
  * When the user submits a prompt, if the input is greater than 5 characters, Citrine's orchestrator automatically reads the query, runs a vector-based semantic search across all indexed memories, and retrieves the top 3 most relevant context snippets.
  * These snippets are dynamically injected into the system prompt inside `<semantic_memory_injection>` XML blocks *before* the ReAct loop starts, providing precise, real-time context retrieval.

---

## 3. The Dream Loop & Consolidation Daemon

While the TUI app is running, an independent background daemon thread (`IdleDaemon` in `src/daemon.py`) monitors user activity.

### Idle Detection & Dreaming

If no keyboard or mouse events are registered for 3 minutes (180 seconds):

1. The daemon triggers the **Dream Loop** (`DreamLoop`).
2. The Dream Loop analyzes the active `turns/` logs from the current session.
3. It filters out transient tool outputs, identifies recurrent patterns, extracts successful commands, and consolidates these lessons into the staging folder.
4. The **Librarian** then integrates these consolidated facts into `general.md`, `INDEX.md`, or the specialized memory directories, committing the changes to Git.

### Ambient Murmurs

If the terminal is idle for 3 minutes, the TUI also outputs a subtle, low-contrast text cue (and optional text-to-speech sound) to represent Citrine's background cognitive activity ("Citrinitas is stagnant...", "Re-indexing workspace AST..."). This adds an aesthetic feeling of an active, living cognitive shell.

---

## 4. Session Folder Layout

Transient turn histories and artifact outputs are cleanly isolated by session under `.citrine/memory/sessions/`:

```text
.citrine/
├── memory/
│   ├── INDEX.md
│   ├── USER.md
│   ├── general.md
│   ├── domain/
│   ├── tools/
│   └── workflows/
└── workspace/
    └── <session_timestamp>_<uuid>/
        ├── output/
        │   └── (Synthesized files, artifact reports, etc.)
        └── turns/
            ├── turn_2026-05-21_2045_turn1/
            └── turn_2026-05-21_2048_turn2/
```

This partition ensures that temporary logs and massive raw tool returns do not leak into the global memory index.
