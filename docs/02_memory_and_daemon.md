# Memory, Semantic Auto-Injection & Background Daemons

Citrine features a multi-tiered memory architecture designed to persist context and consolidate domain knowledge across multiple interactive sessions without causing context bloat.

---

## 1. Dual-Root Memory Architecture & Git Versioning

Citrine operates on a **Dual-Root Architecture**, cleanly separating your global cognitive profile from your isolated project environments:

### The Global Brain (Installation Directory)

All permanent knowledge accumulated by Citrine is stored globally under the installation directory:
`CITRINE_INSTALL_DIR/.citrine/memory/`

This folder operates as a fully decoupled, nested Git repository. By maintaining Git versioning over the cognitive state files:

1. Every time Citrine learns a new fact, updates a tool outline, or logs a consolidated skill, the system automatically performs an atomic git commit.
2. This creates a fully auditable, step-by-step timeline of the model's cognitive growth.

### The Local Workspace (Project Directory)

Session logs, transient data, and project-specific rulebooks live inside the folder you are actively working in:
`WORKSPACE_ROOT/.citrine/`

---

## 2. Memory Organization (Levels 1 to 3)

The memory system is structured hierarchically to control what context enters the LLM's active prompt:

* **Level 1: Ephemeral Scratchpad (Short-Term Memory)**
  * `scratchpad.md`: A live working to-do list (`WORKSPACE_ROOT/.citrine/sessions/[session_id]/scratchpad.md`) that the agent actively edits mid-session using its file tools to track current tasks.
  * `session_summary.md`: A transient scratchpad summarizing active goals and findings, automatically generated when exiting the session.
* **Level 2: Hierarchical Profile & General Memory**
  * `MASTER_INDEX.md` (Global): Maps out the registry of all projects/workspaces the user works on.
  * `USER.md` (Global): Stores consolidated preferences and interaction styles safely in the global brain.
  * `AGENTS.md` (Local): Stores per-project instructions, coding guidelines, and rules, acting as the local workspace's active rulebook.
  * `MEMORY.md` (Local Memory): A semantic routing table for the agent's long-term domain memory.
  * `tools/`, `domain/`, and `workflows/` (Global): Folders containing specific Markdown summaries about tool behavior and domain standards.
  * **Instant Persistence (`remember_fact`)**: The model uses this Hermes-style tool to instantly `add`, `replace`, or `remove` facts exclusively to `USER.md`. It enforces a strict character budget (1,375 for user) requiring manual consolidation. Edits use a "Frozen Snapshot" tradeoff—saving instantly to disk but only appearing in the system prompt on the next session.
* **Level 3: Live Semantic Auto-Injection**
  * To prevent the LLM's prompt from becoming saturated, Citrine uses **Semantic Retrieval**.
  * When the user submits a prompt, Citrine runs a vector search across all indexed memories and retrieves the top 3 most relevant context snippets, injecting them into the system prompt.

---

## 3. The Dream Loop & Consolidation Daemon

While the TUI app is running, an independent background daemon thread (`IdleDaemon` in `src/daemon.py`) monitors user activity.

### Idle Detection & Dreaming

If there is at least one unconsolidated session and the terminal has been idle for 10 minutes of absolute typing silence:

1. The daemon triggers the **Micro-Dream Loop** (`DreamLoop`), acting as an automated "coffee break" janitor.
2. The Micro-Dream Loop analyzes the active `turns/` logs from the session you just completed.
3. It filters out transient tool outputs, identifies new insights, and appends them to the staging folder or `USER.md`.
4. The **Librarian** then integrates these consolidated facts into `USER.md`, `MEMORY.md`, or the specialized memory directories, committing the changes to Git.

### Ambient Murmurs

If the terminal is idle for 3 minutes, the TUI also outputs a subtle, low-contrast text cue (and optional text-to-speech sound) to represent Citrine's background cognitive activity ("Citrinitas is stagnant...", "Re-indexing workspace AST..."). This adds an aesthetic feeling of an active, living cognitive shell.

---

## 4. Session Folder Layout

Transient turn histories and artifact outputs are cleanly isolated by session under `.citrine/memory/sessions/`:

```text
.citrine/
├── memory/
│   ├── MEMORY.md
│   ├── USER.md

│   ├── domain/
│   ├── tools/
│   └── workflows/
└── sessions/
    └── <session_timestamp>_<uuid>/
        ├── output/
        │   └── (Synthesized files, artifact reports, etc.)
        └── turns/
            ├── turn_2026-05-21_2045_turn1/
            └── turn_2026-05-21_2048_turn2/
```

This partition ensures that temporary logs and massive raw tool returns do not leak into the global memory index.
