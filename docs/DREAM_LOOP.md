# The Dream Loop & Background Daemon

The Dream Loop (`src/agents/dream_loop.py`) is a background task that asynchronously synthesizes and consolidates recent conversational traces into persistent, structured knowledge. It is orchestrated by the `IdleDaemon` (`src/daemon.py`).

## Architecture

The system is composed of three main layers:
1. **`IdleDaemon`**: Watches for inactivity and manages process locks.
2. **`BackgroundAgent`**: The base scaffolding providing shared LLM tool-calling and execution capabilities outside the TUI thread.
3. **`DreamLoop`**: The specific agent logic that consolidates memory.

### The Idle Daemon (`src/daemon.py`)
The daemon runs as an `asyncio.Task` in the background. It continuously monitors the `.citrine/sessions/` directory.

**Trigger Conditions:**
The daemon will only trigger a dream cycle if **both** conditions are met:
1. There is at least 1 unconsolidated session (a session directory containing `turns/` but lacking a `.dreamed` marker file).
2. The user has been completely idle (no modified files in the session directory) for greater than `dream_idle_timeout` seconds (default 10 minutes).

**Locking:**
To prevent concurrent dream loops from corrupting memory files, the daemon uses a filesystem lock (`.citrine/memory/.dream_lock`). A stale lock timeout (default 1 hour) ensures the system recovers if a previous loop crashed.

**Execution Flow:**
1. Triggers `DreamLoop.run()` on recent sessions.
2. Checks for Librarian promotion candidates via `DreamLoop.get_promotion_candidates()`.
3. If candidates exist, runs `DreamLoop.run_librarian()`.
4. (Optional) Triggers the `WorkspaceWikiLoop` to map codebase changes.

### The Background Agent (`src/agents/background_agent.py`)
All background tasks (DreamLoop, WikiLoop) inherit from `BackgroundAgent`. It sets up a headless environment:
- Loads the `KernelAdapter` directly.
- Handles iterative tool calling (`_call_with_tools`) using the standard Tool Registry, but bypassing the `agent_loop.py` ReAct machinery and `PromptMiddleware`.
- Allows background agents to modify the same artifacts (like `USER.md` or staging files) that the main agent edits.

### The Dream Pass (`src/agents/dream_loop.py`)

The actual Dream pass runs in three steps:

#### Step 1: Orient
The agent reads existing memory files (`MEMORY.md`, `USER.md`) and existing staging files (`.citrine/memory/domain/*.md`, etc.). This context ensures the LLM merges new insights rather than duplicating existing notes.

#### Step 2: Consolidate
It parses the recent raw sessions using `MemoryScribe.get_session_chronology()`, converting chat histories into a flattened, chronologically ordered log.

#### Step 3: Prune & Update
The agent is invoked with a specialized system prompt (`.citrine/prompts/dream.md`). It uses the `write_staging_memory` and `append_user_profile` tools to update the `.citrine/memory/` directory. The LLM is strictly instructed to append to `USER.md` rather than entirely overwriting it.

## The Librarian Pass

While the Dream pass generates scattered staging files, the Librarian pass is responsible for "promoting" mature staging notes into permanent documentation. 

If a staging file in a configured directory (e.g., `domain`, `tools`) exceeds a certain length (defined by `promotion_threshold` in `config.yaml`, default 100 lines), it becomes a promotion candidate. 
The Librarian agent reads the bloated staging file and rewrites it into a concise, well-structured, permanent artifact in the core workspace, clearing the staging file afterward.
