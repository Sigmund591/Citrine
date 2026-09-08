# The Tool System

> Citrine's tool layer — how tools are defined, registered, secured, dispatched, and extended.

## Overview

Citrine's tool system is built on two opinionated bets:

1. **Pydantic as the schema engine.** Every tool is a Python function decorated with `@toolbox.tool()` (the in-house `CitrineToolBox` registry). Pydantic models built from each function's signature handle schema generation, validation, and argument parsing. Citrine never hand-writes JSON Schema.

2. **Security by default.** Tools start locked. The agent must explicitly load a skill's playbook before the system unlocks its tools. The default set of always-available tools is deliberately minimal — enough to navigate files and reason, but not enough to do damage.

All tools run **in-process** through `ToolRegistry`, which exposes the pydantic-generated schemas to the ReAct loop and dispatches calls through the same `CitrineToolBox` instance. The registry separates the complete set of registered tools from the capability set exposed to the model for the current session.

---

## Architecture

```text
src/tools/
├── registry.py             ← ToolRegistry, CitrineToolBox instance, tool decorators, dispatch
├── workspace_context.py    ← WorkspaceContext (formerly ToolExecutor), path sandbox, session binding
├── tool_executor.py        ← Backward-compatible facade re-exporting registry & workspace_context
├── tool_allowlist.py       ← DEFAULT_UNLOCKED_TOOLS and skill-based unlock logic
├── code_intelligence.py    ← ASTManager (Python structural analysis)
├── subprocess_utils.py     ← Async subprocess runner with timeouts
└── builtin/
    ├── __init__.py
    ├── file_ops.py          ← read_file, write_file, multi_edit, grep
    ├── code_ops.py          ← parse_ast, get_symbol_definition, type_check_file
    ├── search_ops.py        ← list_skills, load_skill
    ├── memory_ops.py        ← list_past_sessions, read_past_session, search_past_sessions, add/replace/remove_user_profile_fact, plan
    ├── sys_ops.py           ← run_python_snippet, run_bash_command, get_env, final_answer, list_workspaces
    └── web_ops.py           ← web_search, read_urls
```

### Dependency Flow

```text
@toolbox.tool() decorators in builtin/*.py
    │
    ▼
CitrineToolBox instance (registry.py)
    │
    ├──► ToolRegistry.get_litellm_tools()  → JSON Schema for LiteLLM
    │         │
    │         └──► Filters by unlocked_tools set
    │
    └──► ToolRegistry.dispatch()  → toolbox.call_tool() in-process
```

---

## The Registry (`registry.py`)

### The CitrineToolBox Singleton

A single `CitrineToolBox("Citrine Core Tools")` instance is created at module load in `src/tools/registry.py`:

```python
toolbox = CitrineToolBox("Citrine Core Tools")
```

Every tool module in `builtin/` imports this instance and decorates functions with `@toolbox.tool()`. When `discover_builtin_tools()` runs, it dynamically imports all modules in `src/tools/builtin/`, which triggers the decorators and registers every tool with CitrineToolBox.

### `ToolRegistry`

This is the in-process registry used by the ReAct loop. It wraps the CitrineToolBox instance and adds:

**Tool locking** via `unlocked_tools: set[str]`:

```python
DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset({
    "read_file", "write_file", "multi_edit", "grep", "run_bash_command",
    "list_past_sessions", "read_past_session", "search_past_sessions",
    "add_user_profile_fact", "replace_user_profile_fact", "remove_user_profile_fact",
    "plan", "load_skill", "list_skills", "list_workspaces",
    "web_search", "read_urls", "final_answer", "run_python_snippet",
})
```

Only tools in this set are included in `get_litellm_tools()`. Everything else exists in CitrineToolBox but is invisible to the LLM until explicitly unlocked.

**Schema generation** via `get_litellm_tools()`:

Iterates `toolbox.list_tools()`, filters by `unlocked_tools`, and transforms each tool's schema into LiteLLM's expected format:

```python
{
    "type": "function",
    "function": {
        "name": t.name,
        "description": t.description,
        "parameters": _clean_schema(t.parameters),  # JSON Schema from Pydantic
    }
}
```

The `_clean_schema()` interceptor is a critical component that aggressively minifies the Pydantic JSON schema by stripping out framework bloat like `title`, `default`, top-level `type: object`, and verbose `anyOf` arrays for optionals. This saves hundreds of tokens per turn and sharpens the LLM's focus.

**Dispatch** via `dispatch(name, raw_args)`:

Parses JSON arguments, calls `toolbox.call_tool(name, args)`, and extracts the text content. All errors are caught and returned as `[ERROR]` strings — dispatch never throws.

---

## The Workspace Context (`workspace_context.py`)

### `WorkspaceContext` (and `ToolExecutor` alias)

The `WorkspaceContext` class (aliased as `ToolExecutor` for backward compatibility) is the **security boundary** that tools operate within. It is a module-level singleton — exactly one workspace context per process — so tools can reach it from any thread:

- `workspace_root`: The resolved project root. All relative paths are resolved against this.
- `install_dir`: The Citrine installation directory (where `skills/`, `identity.md`, etc. live).
- `session_id`: Set per-session through the single mutation point `bind_session(session_id)`. Every caller that (re)points the executor at a session — `main.py` (mount / home reset) and `SessionController.load_session` — goes through this method rather than assigning `session_id` directly, so `grep bind_session` is a complete inventory of who changes session state. Per-turn output folder routing is handled directly in `agent_loop.execute_turn`.
- `ast_manager`: The `ASTManager` instance for Python structural analysis.

**Path resolution (`_resolve_path`)** is the primary security mechanism:

1. Resolves the path relative to `workspace_root`.
2. Checks `is_relative_to(workspace_root)` — blocks path traversal.
3. Blocks writes to `install_dir` if it's outside the workspace.

Every file-touching tool calls `get_executor()._resolve_path(path)` (or `get_workspace_context()._resolve_path(path)`) before doing anything.

### The `get_executor()` Pattern

Tools access the `WorkspaceContext` via module-level `get_executor()` / `get_workspace_context()` functions. `WorkspaceContext.__init__` rebinds the module global, so constructing a new context (e.g. in tests) automatically repoints `get_executor()`. It's a deliberate singleton — there's exactly one workspace context per process.

---

## Native vs. External MCP Tools

Historically, Citrine used the FastMCP library to wrap its native tools. However, using an external protocol SDK purely for in-process Python functions was inefficient. The core value of FastMCP for native tools was generating JSON schemas from Python type hints. This was replaced by direct schema generation in `ToolRegistry` via `pydantic.create_model()`, providing $O(1)$ dispatch for native tools.

**Today, Citrine uses a hybrid architecture:**
- **Native Tools** (`file_ops`, `search_ops`) run entirely in-process for speed and deep workspace integration, managed directly by `ToolRegistry`.
- **External Tools** (Git, Docker, etc.) are dynamically loaded from standard MCP servers using the official Python `mcp` SDK, managed by `MCPProvider`s.

This gives Citrine the best of both worlds: strict in-process control over workspace safety with $O(1)$ dispatch, while effortlessly scaling its capabilities via the open-source MCP ecosystem.

> [!NOTE]
> Tool discovery imports each built-in module once so its `@toolbox.tool()` decorators register functions directly on the shared `ToolRegistry` instance. `ToolRegistry` controls visibility and unlocking independently of registration.

---

## Built-in Tool Domains

*Note: The exact schema and capabilities of each tool are maintained as single sources of truth in their respective Python files under `src/tools/builtin/`. What follows are the architectural and opinionated design decisions for these tool domains, rather than duplicate API documentation.*

### Always Unlocked (Default Set)

#### File Operations (`file_ops.py`)

- **Atomic file operations (`read_file`, `write_file`):** Dedicated, single-purpose tools with flat schemas eliminate conditional parameters and cognitive overhead for smaller models.
- **Batched Atomic Editing (`multi_edit`):** `multi_edit` validates all search/replace blocks atomically in memory before writing to disk, producing a single unified diff and saving iteration budget. All file modifications are consolidated on `multi_edit`.
- **Dedicated Content Grep (`grep`):** `grep` performs regex or substring content searches across files and directories, returning line numbers and configurable surrounding context lines without requiring follow-up reads. All content searches are consolidated on `grep`.
- **Smart Context Truncation:** `read_file` uses a budget-aware "Top & Tail" approach. It ensures large files don't exceed `agent.max_tool_result_chars` by extracting the top ~45%, the bottom ~45%, and injecting an actionable `[TRUNCATED]` stub so the agent can query the missing middle. It also prepends line numbers so the model can orient itself for edits.
- **System prompt files read-blocked:** `identity.md`, `FILE_TREE.md`, etc., return an error explaining the content is already in the system prompt.
- **Git-versioned memory commits:** Any write/patch/delete to files under `.citrine/memory/` triggers an automatic `git add . && git commit`.

#### Skill Discovery (`search_ops.py`)

- `list_skills` / `load_skill`: discover and unlock capability packs from the workspace manifest.
- Loading a skill unlocks its `allowed-tools` in the `ToolRegistry` for the current turn.

#### Memory Operations (`memory_ops.py`)

- **Blind to current session:** `read_past_session` and `list_past_sessions` filter out the active `session_id`. The agent can only recall *past* sessions.
- **Atomic Session Recall:** `list_past_sessions`, `read_past_session`, and `search_past_sessions` provide zero-conditional access to session history.
- **SQLite FTS5 search:** `search_past_sessions` uses FTS5 via `DatabaseManager` with bracket-delimited match highlights.
- **Atomic Profile Fact Management:** `add_user_profile_fact`, `replace_user_profile_fact`, and `remove_user_profile_fact` curate `USER.md` with explicit, flat arguments.
- **Character budget enforcement:** Profile updates enforce `memory.user_profile_max_chars`, prompting consolidation via replacement if exceeded.
- **Backup before edit:** Profile updates trigger `WorkspaceManager.backup_file()` before every edit.

#### System Operations (`sys_ops.py`)

- **Network sandboxing and isolation:** `run_python_snippet` uses `-I` (isolated mode) and optionally blocks network access via `unshare -rn`.
- **Destructive command blocklists:** `run_bash_command` blocklists destructive commands (`rm -rf`, `sudo`, `mkfs`) using simple string-contains checks.
- **Masking sensitive keys:** `get_env` masks values for keys containing `TOKEN`, `SECRET`, `PASSWORD`, etc.
- **Identity tool for `final_answer`:** Implementation just returns `"SUCCESS"` while the ReAct loop intercepts the content directly. Note: this tool is *explicitly required* to end a turn. Reasoning models tend to trap answers in their internal `<think>` block, and the explicit JSON schema of `final_answer` acts as a format attractor to successfully pull them out.

#### Web Operations (`web_ops.py`)

- **Explicit Tools:** `web_search` and `read_urls` are separated so the model has explicit, easily selectable capabilities rather than struggling with abstract enum flags.
- **Parallel fetching:** `read_urls` fetches up to 5 URLs concurrently via `asyncio.gather()`.
- **Trafilatura extraction:** Extracts main content with fallback to regex stripping; binary content is rejected.
- **Context protection:** Hard truncation at 20,000 characters per URL and a 5MB download limit.

### Locked Tools (Require Skill Loading)

Tools like Code Intelligence (`code_ops.py`) and Environment Access (`get_env`) exist in `CitrineToolBox` but are invisible to the LLM until unlocked via the `load_skill` tool. See `src/tools/builtin/` for their explicit capabilities.

---

## The Skill System

Skills are Citrine's mechanism for extending the agent's capabilities without bloating its default context. They follow a "load on demand" pattern:

### Structure

```text
skills/
├── creative/
│   └── ascii-art/
│       └── SKILL.md
├── research/
│   ├── arxiv/
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── search_arxiv.py
│   ├── polymarket/
│   │   ├── SKILL.md
│   │   └── references/
│   │       └── api-endpoints.md
│   └── DESCRIPTION.md          ← Optional category description
└── software-development/
    └── ...
```

### The Playbook (`SKILL.md`)

Every skill has a `SKILL.md` file with:

**YAML frontmatter** (read by `load_skill` for metadata):

```yaml
---
name: arxiv
description: "Search arXiv papers by keyword, author, category, or ID."
version: 1.0.0
metadata:
  citrine:
    tags: [Research, Arxiv, Papers]
    related_skills: [ocr-and-documents]
---
```

**The playbook body**: Markdown instructions the agent reads to learn how to use the skill. This is injected directly into the conversation as a tool result.

**`allowed-tools:` marker** (optional): A line anywhere in the content listing tools to unlock:

```bash
allowed-tools: run_bash_command, fetch_urls
```

### The Discovery-Load Flow

```text
Agent calls list_skills()
    │
    ▼
search_ops.py: list_skills()
    │
    ├──► Reads workspace_root/.citrine/workspace.yaml (via workspace_manifest.load())
    └──► Returns: "- **name**: description" for each entry
         (file paths are internal — never shown to agent)

Agent calls load_skill("arxiv")
    │
    ▼
search_ops.py: load_skill()
    │
    ├──► Reads workspace_root/.citrine/workspace.yaml (via workspace_manifest.load())
    ├──► Finds matching entry by name (case-insensitive)
    ├──► Resolves path against install_dir/skills/
    ├──► Refuses if skill is not registered in manifest
    │
    ├──► Reads SKILL.md content
    ├──► Parses "allowed-tools:" line
    ├──► Calls registry.unlock_tool() for each declared tool
    └──► Returns the playbook with a display-only `[UNLOCKED_TOOLS: ...]` marker
          │
          ▼
     ReAct loop (agent_loop.py):
          ├──► Drains structured registry unlock events
          ├──► Persists them on the corresponding tool event
          └──► Replays that field at the next turn
```

> [!IMPORTANT]
> `load_skill` is the only runtime authority for capability expansion. Reading a `SKILL.md` through a file tool provides instructions but does not unlock its tools. The visible marker exists for model awareness only; replay uses the structured `TurnEvent.unlocked_tools` field.

### Workspace Capability Manifest (`.citrine/workspace.yaml`)

Each workspace controls what Citrine can do by maintaining a `.citrine/workspace.yaml` manifest. This unified file declares skills, MCP servers, and tool policies:

```yaml
# .citrine/workspace.yaml — Workspace capability manifest
skills:
  - name: code-intelligence
    description: "Codebase navigation and surgical source code modification."
    path: software-development/code-intelligence/SKILL.md
  - name: version-control
    description: "Git operations: staging, committing, branching, diffing."
    path: software-development/version-control/SKILL.md

mcp:
  - name: filesystem
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/path"]

tools:
  # deny: [run_bash_command]   # Remove specific tools from defaults
  # allow: [read_file, write_file]    # Replace defaults entirely (final_answer always included)
```

`path` is resolved relative to `install_dir/skills/` (where the built-in `SKILL.md` files live). The agent **never sees paths** — only names and descriptions from `list_skills`.

When a workspace has no `workspace.yaml`, `list_skills` returns a helpful registration prompt. `load_skill` refuses to load any skill not registered in the manifest, acting as a hard security boundary. A legacy fallback reads `.citrine/skills.yaml` if `workspace.yaml` is absent.

---

## Code Intelligence (`code_intelligence.py`)

The `ASTManager` provides Python-specific structural analysis without reading full file contents:

### Capabilities

| Method | Purpose |
| --- | --- |
| `get_project_outline()` | Walk every `.py` file and list `CLASS: name` / `FUNC: name(args)` |
| `get_file_outline(path)` | Detailed single-file AST: docstrings, imports, classes with methods |
| `find_function_references(name)` | Find `[DEF]` and `[CALL]` sites for a function |
| `find_class_references(name)` | Find `[DEF]`, `[INHERIT]`, and `[INSTANTIATE]` sites |
| `read_symbol(path, name)` | Extract exact source code of a class/function with line numbers |
| `get_imports(path)` | List all import statements |
| `get_imported_by(module)` | Find all files importing a module path |
| `type_check_file(path)` | Run ruff and mypy on a specific file to check for syntax and type errors |

### Design Philosophy

These tools exist to reduce context window consumption. Instead of reading a 400-line file to find one function, `read_symbol` extracts exactly the lines needed. Instead of grepping for a class name and getting noisy results, `find_class_references` uses Python's AST to distinguish definitions from instantiations from inheritance.

All methods use `iter_ast_trees()` from `file_utils.py`, which yields `(path, tree_or_error)` pairs — parse errors are captured per-file rather than crashing the whole operation.

---

## Security Model

### Layers

| Layer | Mechanism | Protects Against |
| --- | --- | --- |
| **Path traversal** | `_resolve_path()` checks `is_relative_to(workspace_root)` | Escaping the workspace via `../` |
| **System file protection** | Writes to install directory blocked | Agent corrupting its own code |
| **Prompt file blocking** | `_is_system_prompt()` check on read/write/patch | Redundant reads, unauthorized prompt edits |
| **Command blocklist** | `run_bash_command` rejects `rm -rf`, `sudo`, etc. | Destructive shell commands |
| **Directory blocklist** | `_delete_file` rejects paths containing `.git`, `.citrine` | Deleting critical system directories |
| **Env masking** | `get_env` redacts keys matching sensitive patterns | Credential exfiltration |
| **Tool locking** | `unlocked_tools` set in registry | Uncontrolled tool access without playbook context |
| **Python isolation** | `run_python_snippet` uses `-I` flag and `unshare -rn` | Site-package pollution, env variable injection, network exfiltration |
| **Download limits** | 5MB fetch limit, binary type rejection | Memory exhaustion, processing unsafe content |
| **Subprocess timeouts** | 10s (Python), 30s (bash), 10-20s (git) | Hanging processes |

---

## Authoring New Tools

### Step-by-Step

1. **Create a new file** in `src/tools/builtin/` or add to an existing one.

2. **Import the CitrineToolBox instance and executor:**

   ```python
   from src.tools.tool_executor import toolbox, get_executor
   from pydantic import Field
   from typing import Annotated
   ```

3. **Define the tool with explicit Pydantic annotations:**

   ```python
   @toolbox.tool(
       name="my_new_tool",
       description="Clear, concise description of what this tool does.",
   )
   async def my_new_tool(
       target: Annotated[str, Field(description="What this parameter means.")],
       optional_flag: Annotated[bool, Field(description="What this flag does.")] = False,
   ) -> str:
       executor = get_executor()
       resolved = executor._resolve_path(target)
       # ... do work ...
       return "[SYSTEM SUCCESS] Done."
   ```

4. **Decide if the tool should be always-unlocked or locked:**
    - Always-unlocked: Add its name to `DEFAULT_UNLOCKED_TOOLS` in `tool_allowlist.py`.
    - Locked: Leave it out. Create a skill playbook with `allowed-tools: my_new_tool`.

5. **The tool is auto-discovered** — `discover_builtin_tools()` imports all modules in `builtin/` via `pkgutil.iter_modules()`. No manual registration needed.

### Conventions

- **Return strings, always.** Tools communicate via return values. `[SYSTEM SUCCESS]` prefix for success, `[ERROR]` or `[TOOL ERROR]` for failures. The ReAct loop keys on these prefixes.

- **Never throw exceptions.** Wrap everything in try/except and return error strings. Exceptions from tool dispatch get caught at the loop level, but they create messy recovery paths.

- **Use `Annotated[type, Field(description=...)]`** for complex parameters to generate JSON Schema descriptions. **However**, for enum parameters like `action`, rely exclusively on Python's `Literal["a", "b"]` instead of natural language descriptions to programmatically enforce choices and minimize schema size. Bare type hints produce parameters with no description, which can cause models to hallucinate argument names if not strictly enforced.

- **Use `get_executor()._resolve_path(path)`** for any file path. Never resolve paths yourself.

- **Async is optional.** Both sync and async tools work — the dispatch pipeline checks `asyncio.iscoroutine()` and awaits if needed.

- **Call `_maybe_commit_memory()`** after any write to `.citrine/memory/`. This keeps the git-versioned memory repository in sync.

---

## Subprocess Utilities (`subprocess_utils.py`)

All external command execution goes through `run_async_subprocess()`:

```python
async def run_async_subprocess(
    cmd: str | list[str],
    cwd: str | None = None,
    timeout: int = 10,
    is_shell: bool = False,
) -> tuple[int, str, str]:
```

- **Shell vs. exec**: `is_shell=True` uses `create_subprocess_shell` (for bash commands); `False` uses `create_subprocess_exec` (for direct invocations like `git`, `ruff`, `mypy`).
- **Hard timeout**: `asyncio.wait_for()` with `process.kill()` on timeout. No orphaned processes.
- **Returns**: `(returncode, stdout, stderr)` as decoded strings.

Every tool that runs external commands (`sys_ops`, `code_ops.type_check_file`) delegates here.
