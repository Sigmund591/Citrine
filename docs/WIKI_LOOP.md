# Workspace Wiki Loop

The `WorkspaceWikiLoop` is a background daemon process that automatically builds and maintains a high-level architectural overview of your codebase (`workspace_overview.md`). It inherits from `BackgroundAgent` (`src/agents/background_agent.py`), sharing the same `KernelAdapter` setup, tool-call parsing, and `_call_with_tools()` helper as the `DreamLoop`.

This solves the "cold start" problem. When Citrine starts a new session or wakes up after a long break, she doesn't need to read every single file or guess what the project does. She simply reads the `workspace_overview.md` file, gaining instant orientation regarding the tech stack, module layout, and entry points.

## How it Works

Unlike the `DreamLoop` (which consolidates memory based on what you *talk* about in your chat sessions), the `WorkspaceWikiLoop` scans the literal *codebase*.

When triggered, it:

1. Reads the `FILE_TREE.md` (the physical map of your project).
2. Runs `git log` to see which files have been modified recently.
3. Samples the contents of key entry points (e.g., `README.md`, `main.py`, `docker-compose.yml`, `pyproject.toml`).
4. Injects any existing `workspace_overview.md` into its context so it can update it incrementally rather than rebuilding from scratch.
5. Uses a specialized LLM prompt (`.citrine/prompts/wiki.md`) to synthesize this into a single, dense markdown document.

## Trigger Mechanism

The Wiki Loop is wired into Citrine's `IdleDaemon` (in `src/daemon.py`).

It runs **in the background, entirely while you are idle.**

Here is the exact sequence of a "Dream Cycle":

1. **Idle Trigger:** You step away from the keyboard for `dream_idle_timeout` seconds (default 10 minutes).
2. **DreamLoop:** Citrine consolidates your recent chat logs into staging memory.
3. **Librarian:** Citrine promotes mature conversational memories into permanent artifacts.
4. **Wiki Loop:** Citrine scans your codebase and updates the `workspace_overview.md`.

You will see the UI status indicator change to **"Surveying"** when this loop is active.

## Configuration

The Wiki Loop can be configured in `.citrine/config.yaml` under the `memory` block:

```yaml
memory:
  # Enable or disable the wiki loop entirely
  wiki_enabled: true
  
  # The maximum number of characters from source files (like README.md) 
  # to feed to the LLM during wiki generation.
  wiki_max_source_chars: 15000
```

## Relationship to the Librarian

It is common to confuse the Wiki Loop with the Librarian, but they serve two distinct purposes with no overlapping responsibilities:

- **The Librarian (Conversation Memory):** Summarizes your chat logs. It tracks *why* you made certain decisions, your personal preferences, and the bugs you've discussed. Output: Many files across `domain/`, `tools/`, and `workflows/`.
- **The Wiki Loop (Codebase Memory):** Summarizes the actual source code. It tracks the literal structure of the project as it exists on disk. Output: Exactly one file (`domain/workspace_overview.md`).

If you discuss the project's architecture in chat, the Librarian might create notes about it. However, the Librarian has access to the `merge_into_artifact` tool, allowing it to smoothly merge your conversational insights directly into the `workspace_overview.md` file created by the Wiki Loop!
