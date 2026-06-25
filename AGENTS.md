<project_overview>

# Citrine Project Rulebook

(FOR CITRINE ONLY)

This is the central `AGENTS.md` configuration for the Citrine repository. It contains essential context, architectural rules, and commands specific to developing the Citrine AI agent framework.

Citrine is an agentic AI coding assistant and terminal UI (TUI) built in Python using the `textual` framework. It features a persistent memory system, background asynchronous task consolidation (Dream Loop), and a dynamic tool execution registry.
</project_overview>

<core_technologies>

## Core Technologies

- **Python 3.11+** (Strict typing encouraged)
- **Textual**: For the TUI (`src/ui/`). UI updates from background threads must be routed through `src/ui/bridge.py` using `self._invoke(_do)`.
- **LiteLLM**: For model-agnostic completions (`src/kernel/`).
- **Pydantic**: For strictly validated tool schemas (`src/tools/tool_executor.py`).
- **FastMCP**: Used for the external MCP tool server (`src/tools/mcp_server.py`).
</core_technologies>

<file_structure>

## File Structure & Responsibilities

- `main.py`: The Textual App entry point and root orchestrator.
- `src/agents/`:
  - `agent_loop.py`: The main ReAct execution loop handling tool calls and LLM generation.
  - `dream_loop.py`: The asynchronous logic that consolidates raw session logs into semantic knowledge.
- `src/daemon.py`: The background daemon runner that triggers `DreamLoop`.
- `src/tools/`: Dynamic tool registry powered by FastMCP. All new tools must use the `@mcp.tool()` decorator from `src.tools.tool_executor` with explicitly annotated parameters (e.g. `Annotated[str, Field(...)]`).
- `src/core/workspace.py`: Generates the `FILE_TREE.md` workspace map and master registry.
- `src/memory/`:
  - `memory_scribe.py`: Manages writes to `.citrine/sessions/` and dynamically rebuilds the `MEMORY.md` semantic router.
- `src/ui/`: Textual widgets. `bridge.py` handles thread-safe UI updates.
</file_structure>

<architectural_rules>

## Architectural Rules & Preferences

1. **Terminology**:
   - **Context / Prompts**: Markdown files injected into the LLM context. Do NOT call these "skills".
   - **Skills**: Functional tools or MCP integrations (e.g., Python scripts in `skills/` with a `SKILL.md` playbook).
   - **Sessions**: Working history logs stored in `.citrine/sessions/` (formerly `workspace/`).
   - **Memory Router**: `MEMORY.md` acts as the Just-In-Time semantic index for all domain knowledge.

2. **UI Threading**: The main loop is an async `textual` loop. Any modifications to UI widgets (e.g. `AgentStatePanel`) from the agent execution thread MUST use `self.ui._invoke()`.
3. **UI Conventions**: See `UI_CONVENTIONS.md` for rules on widgets, key binding priorities (`priority=True`), and theme tokens.
4. **Tool Creation**: Do not run arbitrary shell commands to edit files unless necessary. Prioritize built-in tools (`read_file`, `replace_file_content`, `multi_replace_file_content`, `list_dir`).
5. **Prompt Philosophy (Less is More)**: Keep system prompts purely functional. Avoid imposing heavy behavioral personas or subjective traits in context files. Rely on the system architecture (ReAct loops, validation pipelines) to enforce structural correctness, eliminating the Attention Tax on underlying models.
</architectural_rules>

<common_commands>

## Common Commands

- **Run the TUI**: `python main.py` or `.venv/bin/python main.py`
- **Background Daemon**: The daemon runs asynchronously alongside the TUI to summarize sessions. Do not break the threading model in `daemon.py`.
</common_commands>

<execution_contract>

## Execution Contract

<stop_rules>

- **Stop when complete**: Once you have fully satisfied the user's prompt, stop exploring files and return your answer inside <final_response>...</final_response>` tags.
- **Do not read tests blindly**: Unless the user explicitly asks you to fix or run tests, do not proactively open files in `tests/`.
- **Fail fast**: If a tool call or command fails twice in a row, stop attempting to fix it blindly and ask the user for clarification.
- **Scope limitation**: Limit file exploration strictly to the `src/` directory unless instructed otherwise.
- **Answer directly**: Make your best guess if a configuration file is ambiguous instead of asking an endless string of clarifying questions.
</stop_rules>
</execution_contract>
