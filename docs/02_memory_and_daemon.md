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
  * A scratchpad summarizing the active goals and findings is saved into the transient session workspace (`WORKSPACE_ROOT/.citrine/sessions/`) and queried across sessions.
* **Level 2: Hierarchical Profile & General Memory**
  * `MASTER_INDEX.md` (Global): Maps out the registry of all projects/workspaces the user works on.
  * `USER.md` (Global): Stores consolidated preferences and interaction styles safely in the global brain.
  * `CITRINE.md` (Local): Stores per-project instructions, coding guidelines, and rules, acting as the local workspace's active rulebook.
  * `tools/`, `domain/`, and `workflows/` (Global): Folders containing specific Markdown summaries about tool behavior and domain standards.
* **Level 3: Live Semantic Auto-Injection**
  * To prevent the LLM's prompt from becoming saturated, Citrine uses **Semantic Retrieval**.
  * When the user submits a prompt, Citrine runs a vector search across all indexed memories and retrieves the top 3 most relevant context snippets, injecting them into the system prompt.

---

## 3. The Dream Loop & Consolidation Daemon

While the TUI app is running, an independent background daemon thread (`IdleDaemon` in `src/daemon.py`) monitors user activity.

### Idle Detection & Dreaming

If no keyboard or mouse events are registered for 3 minutes (180 seconds):

1. The daemon triggers the **Dream Loop** (`DreamLoop`).
2. The Dream Loop analyzes the active `turns/` logs from the current session.
3. It filters out transient tool outputs, identifies recurrent patterns, extracts successful commands, and consolidates these lessons into the staging folder.
4. The **Librarian** then integrates these consolidated facts into `USER.md`, `INDEX.md`, or the specialized memory directories, committing the changes to Git.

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
