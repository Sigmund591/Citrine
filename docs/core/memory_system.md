# The Memory System

How Citrine stores, indexes, and recalls knowledge across sessions.

Our memory system is aggressively lean. It relies on **two storage layers, one search database, and zero background processes.** We don't magically inject old conversations into your current context window. Instead, memory is pull-based: the agent searches for past context only when it actively decides it needs it.

| Level | Name | Scope | Storage | Tools to Access |
| :--- | :--- | :--- | :--- | :--- |
| **0** | Working Memory | This turn | Auto-injected into the system prompt | `update_working_memory` |
| **1** | Session Timeline | Cross-session | SQLite database & `.citrine/sessions/` | `search_past_sessions`, `list_past_sessions`, `read_past_session` |
| **2** | Instant Memory | Cross-session | `USER.md` profile & `plan.md` | Profile mutation tools, `plan` |

## Filesystem Layout

```text
.citrine/
├── config.yaml                     ← Memory & session settings
├── MASTER_INDEX.md                 ← Global registry of known workspaces
├── memory/
│   ├── MEMORY.md                   ← Auto-generated index of curated knowledge
│   ├── USER.md                     ← Persistent user profile facts
│   ├── USER.md.bak                 ← Safety snapshot before mutations
│   ├── citrine_memory.db           ← SQLite database for searching past sessions
│   ├── domain/                     ← Curated domain rules (*.md)
│   ├── tools/                      ← Curated tool guides (*.md)
│   └── workflows/                  ← Curated workflow playbooks (*.md)
├── sessions/
│   ├── 20260701_015858/            ← Session folder
│   │   ├── plan.md                 ← Active task plan 
│   │   ├── working_memory.md       ← Scratch notes (wiped on new chat)
│   │   ├── session_raw.log         ← Raw model I/O
│   │   └── turns/                  ← Saved data for each turn
└── logs/                           ← App diagnostic logs
```

## Level 0: The System Prompt

Before every turn, Citrine builds the working memory.

### Prompt Structure (Optimized for Caching)

To take advantage of prompt caching (Anthropic, OpenAI, Ollama), we place all the static, invariant rules at the very top of the prompt. Highly dynamic content (like the turn number or the live project file tree) goes at the absolute bottom. This prevents cache-busting.

Any file injected into the prompt is wrapped in `<system_file name="...">` tags to prevent content bleeding.

### Crucial Injected Files

- **`FILE_TREE.md`:** A live map of your workspace (ignoring `.git`, `node_modules`, etc.). This saves the agent from wasting tool calls blindly poking around the directory structure.
- **`MEMORY.md`:** A compiled table of contents for any markdown files you drop into `.citrine/memory/`. If the agent sees a relevant concept here, it can use the `read_file` tool to load it.

## Level 1: Session Timeline

We save every interaction to disk so you can seamlessly reload old sessions.

Each turn generates:

- `turn.md`: A human-readable log of just that turn.
- `chat_history.json`: The exact state ledger needed to restore the session later.
- `tool_results/`: If a tool output is too massive (like reading a giant log file), we save it to disk instead of bloating the `chat_history.json`.

### SQLite Full-Text Search

Every turn and generated artifact is instantly indexed into an SQLite FTS5 database (`citrine_memory.db`).

When the agent needs to recall past context, it loads the `session-recall` skill, giving it access to:

1. `search_past_sessions(query)`
2. `list_past_sessions(limit)`
3. `read_past_session(offset, session_id)`

## Level 2: Instant Memory

These are files the agent can edit to store long-term facts without bloating the conversation history.

### User Profile (`USER.md`)

This file holds your enduring preferences ("User prefers pytest over unittest"). It is auto-injected into the system prompt on every turn. The agent has dedicated tools to add, replace, or remove facts from this file.

- *Safety Guardrail:* Hard-capped at 4096 characters to prevent bloat. Edits automatically trigger a backup.

### The Plan (`plan.md`)

For complex, multi-step tasks, the agent writes its plan to `plan.md`. Writing it to disk prevents the plan from being evicted or forgotten if the conversational context window gets too full.

### The Scratchpad (`working_memory.md`)

A temporary scratchpad the agent uses to track hypotheses or ruled-out options during a single chat session. It is wiped clean when you start a new chat. Writing to the scratchpad is "free" and does not consume the agent's tool budget.

## No Background Workers

Unlike other systems, Citrine does not run any background cron jobs, nor does it make hidden LLM calls to "summarize" your sessions on exit.

When you edit a memory file, `MEMORY.md` is rebuilt instantly via standard Python logic. When a turn finishes, it is inserted into SQLite instantly. When you close the app, it shuts down instantly.

### Live Auto-Indexing & Git Versioning

Whenever memory documents in `.citrine/memory/` change (via `write_file` or `multi_edit`), `MemoryScribe` rebuilds the `MEMORY.md` index in real time. If `memory.git_versioning: true` is set in `config.yaml`, `MemoryScribe` also creates an atomic Git commit (`Auto-memory: {action} {path}`) in the memory repository.


## Common Pitfalls

1. **Placing memory files in the wrong folder:** Files dumped directly into `.citrine/memory/` are ignored. Put your curated playbooks in the `domain/`, `tools/`, or `workflows/` subdirectories.
2. **Dumping garbage into `USER.md`:** Don't paste massive walls of text into your user profile. The 4096-character limit will block it. Keep facts atomic and concise.
3. **Expecting auto-injection:** Citrine does not auto-inject your custom playbooks into the prompt. It only injects the *index* (`MEMORY.md`). The agent must actively choose to read the specific playbook if it's relevant to the current task.
