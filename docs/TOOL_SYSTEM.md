# The Tool System

> Citrine's tool layer — how tools are defined, registered, secured, dispatched, and extended.

## Overview

Citrine's tool system is built on two opinionated bets:

1. **FastMCP as the schema engine.** Every tool is a Python function decorated with `@mcp.tool()`. FastMCP handles schema generation, Pydantic validation, and argument parsing. Citrine never hand-writes JSON Schema.

2. **Security by default.** Tools start locked. The agent must explicitly load a skill's playbook before the system unlocks its tools. The default set of always-available tools is deliberately minimal — enough to navigate files and reason, but not enough to do damage.

The system has three runtime modes with identical tool definitions but different transport:

| Mode | Transport | Used When |
| --- | --- | --- |
| **In-process** (`_LegacyRegistryProxy`) | Direct Python calls via `mcp.call_tool()` | Boot-time fallback. TUI uses this before the MCP subprocess connects. |
| **Out-of-process stdio** (`MCPClientManager`) | stdio MCP protocol over a subprocess | Default (`mcp.transport: "stdio"` in config.yaml). |
| **Out-of-process SSE** (`MCPClientManager`) | HTTP/SSE over TCP | When `mcp.transport: "sse"` in config.yaml. Supports managed (Citrine-spawned) and unmanaged (external) servers. |

Both modes share the same `@mcp.tool()` definitions. The registry proxy and MCP client are interchangeable — they implement the same `get_litellm_tools()` / `dispatch()` interface.

---

## Architecture

```text
src/tools/
├── tool_executor.py        ← FastMCP instance, _LegacyRegistryProxy, ToolExecutor
├── mcp_server.py           ← Standalone MCP server entry point
├── mcp_client.py           ← MCPClientManager (subprocess lifecycle + client session)
├── code_intelligence.py    ← ASTManager (Python structural analysis)
├── subprocess_utils.py     ← Async subprocess runner with timeouts
└── builtin/
    ├── __init__.py
    ├── file_ops.py          ← file_system_op, patch_file, apply_edits
    ├── code_ops.py          ← AST tools: outline, references, read_symbol, type_check
    ├── search_ops.py        ← codebase_search, semantic index, load_skill
    ├── memory_ops.py        ← session_manager, remember_fact, update_scratchpad
    ├── sys_ops.py           ← run_python_snippet, run_bash_command, get_env, final_response
    ├── git_ops.py           ← git_log, git_blame, git_commit, get_git_status, get_git_diff
    └── web_ops.py           ← research_op
```

### Dependency Flow

```text
@mcp.tool() decorators in builtin/*.py
    │
    ▼
FastMCP instance (tool_executor.py)
    │
    ├──► _LegacyRegistryProxy.get_litellm_tools()  → JSON Schema for LiteLLM
    │         │
    │         └──► Filters by unlocked_tools set
    │
    ├──► _LegacyRegistryProxy.dispatch()  → mcp.call_tool() in-process
    │
     └──► MCPClientManager (mcp_client.py)
              │
              ├──► [stdio] mcp_server.py spawned via StdioServerParameters
              │        └──► Same FastMCP instance, same tools
              │
              └──► [sse]  mcp_server.py spawned via Popen (managed) or external
                         └──► HTTP/SSE on http://host:port/sse
```

---

## The Registry (`tool_executor.py`)

### The FastMCP Singleton

A single `FastMCP("Citrine Core Tools")` instance is created at module load:

```python
mcp = FastMCP("Citrine Core Tools")
```

Every tool module in `builtin/` imports this instance and decorates functions with `@mcp.tool()`. When `discover_builtin_tools()` runs, it dynamically imports all modules in `src/tools/builtin/`, which triggers the decorators and registers every tool with FastMCP.

### `_LegacyRegistryProxy`

This is the in-process registry used by the ReAct loop. It wraps the FastMCP instance and adds:

**Tool locking** via `unlocked_tools: set[str]`:

```python
DEFAULT_UNLOCKED_TOOLS: frozenset[str] = frozenset({
    "file_system_op", "session_manager", "remember_fact", "update_scratchpad",
    "load_skill", "list_workspaces", "codebase_search", "sync_semantic_index",
    "get_env", "research_op", "final_response", "run_python_snippet",
})
```

Only tools in this set are included in `get_litellm_tools()`. Everything else exists in FastMCP but is invisible to the LLM until explicitly unlocked.

**Schema generation** via `get_litellm_tools()`:

Iterates `mcp._tool_manager.list_tools()`, filters by `unlocked_tools`, and transforms each tool's schema into LiteLLM's expected format:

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

Parses JSON arguments, calls `mcp.call_tool(name, args)`, and extracts the text content from FastMCP's response format. All errors are caught and returned as `[ERROR]` strings — dispatch never throws.

### `ToolExecutor`

The `ToolExecutor` class is *not* a tool dispatcher. It's the **workspace context** — the security boundary that tools operate within:

- `workspace_root`: The resolved project root. All relative paths are resolved against this.
- `install_dir`: The Citrine installation directory (where `skills/`, `identity.md`, etc. live).
- `session_id` / `session_dir`: Set per-turn by the ReAct loop.
- `ast_manager`: The `ASTManager` instance for Python structural analysis.
- `semantic_manager`: The `SemanticSearchManager` for vector-based code search.

**Path resolution (`_resolve_path`)** is the primary security mechanism:

1. Resolves the path relative to `workspace_root`.
2. Checks `is_relative_to(workspace_root)` — blocks path traversal.
3. Blocks `AGENTS.md` at workspace root (prevents agent self-modification).
4. Blocks writes to `install_dir` if it's outside the workspace.

Every file-touching tool calls `get_executor()._resolve_path(path)` before doing anything.

### The `get_executor()` Pattern

Tools access the `ToolExecutor` via a module-level `get_executor()` function. This works because `ToolExecutor.__init__` sets a module-global `_global_executor`. It's a deliberate singleton — there's exactly one workspace context per process.

---

## The MCP Architecture

### Why MCP?

Citrine uses [FastMCP](https://github.com/modelcontextprotocol/python-sdk) for two reasons:

1. **Schema generation**: Pydantic `Annotated[str, Field(description=...)]` type hints automatically produce validated JSON Schema. No hand-written schemas that drift out of sync.

2. **Decoupled server mode**: The same tools can run as a standalone MCP server (`python -m src.tools.mcp_server`), allowing external MCP clients (other agents, IDEs, etc.) to use Citrine's tools without running the TUI.

### The MCP Server (`mcp_server.py`)

A standalone entry point that:

1. Reads `CITRINE_WORKSPACE_ROOT` and `CITRINE_SESSION_ID` from environment.
2. Creates a `ToolExecutor` with the workspace context.
3. Calls `discover_builtin_tools()` to register all tools.
4. Marks locked tools by prepending `[LOCKED]` to their descriptions.
5. Determines the transport mode using a priority chain:
   - `CITRINE_MCP_TRANSPORT` environment variable (highest priority)
   - `mcp.transport` from `.citrine/config.yaml`
   - Default: `"stdio"`
6. Starts the server:
   - **stdio**: `mcp.run()` — listens on stdin/stdout for MCP protocol messages.
   - **SSE**: `mcp.run(transport="sse")` — starts a uvicorn HTTP server on the configured host/port. Host and port are read from `CITRINE_MCP_HOST` / `CITRINE_MCP_PORT` environment variables (set by the client when spawning a managed server), falling back to `127.0.0.1:8000`.

> [!NOTE]
> Logging is redirected to `.citrine/logs/mcp_server.log` instead of stderr to prevent corrupting the TUI's terminal output when running as a subprocess. In SSE mode, uvicorn's internal logs are also controlled by FastMCP's log level settings.

### The MCP Client (`mcp_client.py`)

`MCPClientManager` manages the full lifecycle of a server connection. It reads the transport mode from `config.yaml` at construction time and dispatches to the appropriate transport loop.

**Construction**:

Reads the `mcp.*` config block to determine transport settings:

```python
self._transport = citrine_config.get("mcp.transport", "stdio")  # "stdio" or "sse"
self._managed = citrine_config.get("mcp.managed", True)          # spawn server?
self._server_url = citrine_config.get("mcp.server_url", "http://127.0.0.1")
self._port = citrine_config.get("mcp.port", 8000)
self._connect_timeout = citrine_config.get("mcp.connect_timeout", 10)
self._max_retries = citrine_config.get("mcp.max_retries", 5)
```

**Startup (`start()`)** branches on transport:

| Transport | Background Task | Server Spawn |
| --- | --- | --- |
| `stdio` | `_run_stdio_client_loop()` | Implicit via `StdioServerParameters` |
| `sse` | `_run_sse_client_loop()` | Explicit `Popen` if `managed=true` |

**stdio transport** (`_run_stdio_client_loop()`):

Identical to the original implementation — spawns `python -m src.tools.mcp_server` as a subprocess, connects via `stdio_client(server_params)`, and holds the session open until `_stop_event`.

**SSE transport** (`_run_sse_client_loop()`):

1. If `managed=true`: Spawns the server as a subprocess via `Popen` with environment variables `CITRINE_MCP_TRANSPORT=sse`, `CITRINE_MCP_PORT`, and `CITRINE_MCP_HOST`.
2. Waits for server readiness using `_wait_for_server()` — an exponential-backoff retry loop that polls the server URL via `httpx`. Starts at 0.5s delay, doubling up to `connect_timeout`. If the managed subprocess exits prematurely, it aborts immediately.
3. If `managed=false`: Skips the spawn step and connects directly to the configured `server_url:port`.
4. Connects via `sse_client(url)` from the MCP SDK.
5. Opens `ClientSession`, initializes, and populates the tools cache.
6. Blocks on `_stop_event`.

**Shared tool cache population** (`_populate_tools_cache()`):

Both transports call this after `session.initialize()`. It fetches `session.list_tools()`, parses `[LOCKED]` prefixes, runs `_clean_schema()` to minify JSON Schema, and populates `self.server_tools`.

**Tool locking** mirrors the in-process registry:

- `locked_tools: set[str]` — tools that require skill loading before use.
- `discovered_tools: set[str]` — tools unlocked during the current turn.
- `clear_discovered_tools()` — re-locks everything the agent unlocked this turn. Called at the start of each new turn by the ReAct loop.
- `unlock_tool(name)` — moves a tool from locked to discovered.

**Dispatch (`dispatch(name, raw_args)`)**:

1. Checks if the tool is locked → returns a specific error telling the agent to use `load_skill`.
2. Checks if the tool exists → returns unknown tool error.
3. Parses JSON arguments.
4. Calls `self.session.call_tool(name, arguments=args)`.
5. Extracts text content from MCP `Content` objects.
6. **SSE resilience**: Catches transport-level errors (closed connection, disconnect, EOF, broken pipe) and returns them as `[TOOL ERROR]` strings rather than raising exceptions. This allows the ReAct loop to handle the failure gracefully.

**Shutdown (`stop()`)**:

1. Sets `_stop_event`, which causes the active client loop to exit the `async with` blocks, tearing down the `ClientSession`.
2. Calls `_terminate_managed_server()`, which sends `SIGTERM` to the managed subprocess (if one exists). If the process doesn't exit within 5 seconds, it escalates to `SIGKILL`.

---

## Built-in Tool Catalog

### Always Unlocked (Default Set)

These tools are available to the agent on every turn without loading any skill:

#### File Operations ([file_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/file_ops.py))

| Tool | Description |
| --- | --- |
| `file_system_op` | Swiss-army file tool. Actions: `read`, `write`, `list`, `stat`, `rename`, `delete`, `mkdir`. |
| `patch_file` | String replacement: finds an exact unique substring and replaces it. |
| `apply_edits` | Multi-file SEARCH/REPLACE blocks with atomic validation (two-pass: validate all → write all). |

**Opinionated decisions:**

- **`file_system_op` is a single multiplexed tool** rather than seven separate tools. This relies on the "Swiss Army Knife" pattern. We use Python's `Literal` enum (`Literal["read", "write", ...]`) instead of natural language descriptions. This guarantees the LLM cannot hallucinate invalid actions, saves tokens, and centralizes file system ops into a single tool definition.

- **`read_file` adds line numbers** (`{lineno:4d} | {line}`) so the model can orient itself for edits. The header includes total line count and the displayed range.

- **System prompt files are read-blocked.** `identity.md`, `FILE_TREE.md`, `MEMORY.md`, `USER.md`, and `AGENTS.md` return an error explaining the content is already in the system prompt. This prevents the model from wasting a tool call reading what it already has.

- **`apply_edits` uses two-pass atomic writes.** Pass 1 validates every SEARCH block across every file in memory. If *any* block fails to match, *nothing* is written and the agent gets a detailed error. Pass 2 writes all files only after complete validation. This prevents partial edits that leave files in broken states.

- **Git-versioned memory commits.** Any write/patch/delete to files under `.citrine/memory/` triggers an automatic `git add . && git commit`. This gives the user a full version history of the agent's knowledge changes.

#### Search & Discovery ([search_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/search_ops.py))

| Tool | Description |
| --- | --- |
| `codebase_search` | Unified search: `path_glob` (file finding), `regex_pattern` (ripgrep/grep), or `semantic` (vector search). |
| `sync_semantic_index` | Force-sync the embedding index after changes. |
| `load_skill` | Load a skill's `SKILL.md` playbook and unlock its tools. |

**Opinionated decisions:**

- **`codebase_search` uses strict `Literal` typing** for its actions (`path_glob`, `regex_pattern`, `semantic`) to programmatically enforce valid choices, preventing LLM hallucinations.

- **`codebase_search` prefers `rg` (ripgrep) over `grep`** when available, falling back silently. The tool auto-detects with `shutil.which("rg")`.

- **Path glob auto-wraps**: If the query doesn't contain `*` or `?`, it's wrapped as `*{query}*` for convenience.

- **`PromptBuilder` parses YAML frontmatter** from `SKILL.md` and `DESCRIPTION.md` files to auto-inject a categorized XML index. The agent sees a clean tree, not raw file paths.

#### Memory Operations ([memory_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/memory_ops.py))

| Tool | Description |
| --- | --- |
| `session_manager` | List/read/search past sessions. Actions: `list`, `read` (by offset or ID), `search` (FTS). |
| `remember_fact` | Edit `USER.md` persistent profile. Actions: `add`, `replace`, `remove`. |
| `update_scratchpad` | Overwrite the live session scratchpad. |

**Opinionated decisions:**

- **`session_manager` is blind to the current session.** It filters out the active `session_id` from results. The agent can only recall *past* sessions, not read its own current one.

- **`remember_fact` has a character budget** (`user_profile_max_chars`, default 4096). When the budget would be exceeded, the tool returns the *current* content and instructs the model to consolidate using `replace`. This forces the agent to maintain a curated, dense profile rather than an ever-growing log.

- **`remember_fact` creates a backup** via `WorkspaceManager.backup_file()` before every edit. Changes are immediate but noted as "visible next session" because `USER.md` is injected at turn start.

- **`session_manager` search uses SQLite FTS5** via `DatabaseManager`. Results include ranked snippets with bracket-delimited match highlights.

#### System Operations ([sys_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/sys_ops.py))

| Tool | Description |
| --- | --- |
| `run_python_snippet` | Execute Python in an isolated subprocess (`-I` flag) with network sandboxing (`unshare -rn`). 10s timeout. |
| `run_bash_command` | Execute a shell command in the workspace. 30s timeout. |
| `get_env` | List environment variables (sensitive keys masked). |
| `list_workspaces` | Show all registered workspace roots from `MASTER_INDEX.md`. |
| `final_response` | Deliver the formatted final answer. Intercepted by the ReAct loop. |

**Opinionated decisions:**

- **`run_python_snippet` uses `-I` (isolated mode) and network sandboxing** — no user site-packages, no `PYTHON*` environment variables, and optionally blocked network access via `unshare -rn` (controlled by `agent.block_python_network`). The snippet runs in a clean, isolated interpreter.

- **`run_bash_command` blocklists destructive commands** (`rm -rf`, `sudo`, `mkfs`, `chown`). These are string-contains checks, not parsing — deliberately simple and hard to bypass accidentally.

- **`get_env` masks sensitive keys** by checking for substrings like `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, etc. in variable names. Masked values show `***MASKED***`.

- **`final_response` is an identity tool.** Its implementation just returns `"SUCCESS"` — the ReAct loop intercepts it and handles the content directly. It exists purely as a structured output channel (see [REACT_LOOP.md](file:///mnt/860Evo/Projects/Citrine/Citrine-main/docs/REACT_LOOP.md#why-final_response-is-a-tool)).

#### Web Operations ([web_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/web_ops.py))

| Tool | Description |
| --- | --- |
| `research_op` | Swiss-army research tool. Actions: `search` (DuckDuckGo search) or `fetch` (parallel URL fetching). |

**Opinionated decisions:**

- **`research_op` consolidates web tools** using the Swiss Army Knife pattern with `Literal["search", "fetch"]`. This reduces schema token bloat and groups all external knowledge retrieval under one logical domain.

- **Fetching is parallel by design.** It uses `asyncio.gather()` to fetch up to 5 URLs concurrently, with each fetch running in a background thread via `asyncio.to_thread()`.

- **Content extraction uses trafilatura** with fallback to regex-based HTML stripping. Binary content types (images, video, PDF, etc.) are rejected before download.

- **Hard truncation at 20,000 characters** per URL. This is a context protection measure — the agent can't accidentally fill its window with a single web page.

- **5MB download limit.** Responses exceeding this are rejected pre-decode.

### Locked Tools (Require Skill Loading)

These tools exist in FastMCP but are invisible to the LLM until unlocked via `load_skill`:

#### Code Intelligence ([code_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/code_ops.py))

| Tool | Description |
| --- | --- |
| `get_project_outline` | Full AST map of all classes/functions across the workspace. |
| `find_function_references` | Where a function is defined and called (AST-based). |
| `find_class_references` | Where a class is defined, inherited, or instantiated. |
| `get_file_outline` | Detailed AST map of a single file. |
| `read_symbol` | Extract the exact source code of a class or function by name. |
| `get_imports` | List all imports in a file. |
| `get_imported_by` | Find all files importing a given module. |
| `type_check_file` | Run ruff + mypy on a file. |

#### Git Operations ([git_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/git_ops.py))

| Tool | Description |
| --- | --- |
| `git_log` | Commit history (`--oneline`). |
| `git_blame` | Per-line blame. |
| `git_commit` | Create a commit. |
| `get_git_status` | Short status (`-s`). |
| `get_git_diff` | Diff output. |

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

**YAML frontmatter** (auto-injected at startup):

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

### The Load Flow

```text
Agent calls load_skill("arxiv")
    │
    ▼
search_ops.py: load_skill()
    │
    ├──► Searches skills/ recursively for "arxiv/SKILL.md"
    │    (case-insensitive fallback)
    │
    ├──► Reads SKILL.md content
    │
    ├──► Parses "allowed-tools:" line
    │
    └──► Returns content as tool result:
         "[SYSTEM SUCCESS] Skill 'arxiv' loaded! 
          The following tools are now UNLOCKED: ..."
              │
              ▼
         ReAct loop (agent_loop.py):
              │
              ├──► Detects SKILL.md read in tool result
              ├──► Parses "allowed-tools:" from result
              ├──► Calls registry.unlock_tool() for each tool
              └──► Updates UI turn label with skill name
```

> [!IMPORTANT]
> Tool unlocking happens in *two places*:
>
> 1. The `load_skill` tool itself returns the text, but doesn't unlock anything.
> 2. The ReAct loop's tool dispatch handler detects `SKILL.md` reads and performs the actual unlock.
>
> This dual path also works for `read_file` / `file_system_op` reading a `SKILL.md` directly — the ReAct loop still parses `allowed-tools:` from the result.

### Category Descriptions

`DESCRIPTION.md` files with YAML frontmatter can be placed in category directories:

```yaml
---
description: "Tools for academic research and paper discovery."
---
```

These are displayed alongside the category tag in the auto-injected `<available_skills>` block.

### Session Persistence

At the start of each turn, `execute_turn()` clears all discovered tools and re-scans `chat_history` for `allowed-tools:` markers. This means:

- Skills loaded earlier in the session remain available.
- Skills from previous sessions are NOT available (you must reload them).
- The set of available tools is always deterministic from the session history.

### Workspace-Level Filtering via `AGENTS.md`

By default, Citrine displays all globally available skills to the agent under the `<available_skills>` prompt block. To scope the agent's context and prevent the listing of irrelevant skills, you can configure a filter using a YAML frontmatter list in `AGENTS.md` at the workspace root:

```yaml
---
skills:
  - version-control
  - code-intelligence
---
```

When this frontmatter is present:
- Only the listed skills are displayed inside the `<available_skills>` block in the prompt.
- The agent can only discover and run `load_skill` for the playbooks defined in the allowed list.
- An empty list (`skills: []`) completely hides the `<available_skills>` prompt section, which is ideal for purely non-technical or text-focused workspaces.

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

### Design Philosophy

These tools exist to reduce context window consumption. Instead of reading a 400-line file to find one function, `read_symbol` extracts exactly the lines needed. Instead of grepping for a class name and getting noisy results, `find_class_references` uses Python's AST to distinguish definitions from instantiations from inheritance.

All methods use `iter_ast_trees()` from `file_utils.py`, which yields `(path, tree_or_error)` pairs — parse errors are captured per-file rather than crashing the whole operation.

---

## Security Model

### Layers

| Layer | Mechanism | Protects Against |
| --- | --- | --- |
| **Path traversal** | `_resolve_path()` checks `is_relative_to(workspace_root)` | Escaping the workspace via `../` |
| **System file protection** | `AGENTS.md` blocked at workspace root | Agent modifying its own rules |
| **Installation protection** | Blocks writes to `install_dir` if outside workspace | Agent tampering with Citrine itself |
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

2. **Import the FastMCP instance and executor:**

   ```python
   from src.tools.tool_executor import mcp, get_executor
   from pydantic import Field
   from typing import Annotated
   ```

3. **Define the tool with explicit Pydantic annotations:**

   ```python
   @mcp.tool(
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
   - Always-unlocked: Add its name to `unlocked_tools` in `_LegacyRegistryProxy.__init__()`.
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

Every tool that runs external commands (`git_ops`, `sys_ops`, `code_ops.type_check_file`) delegates here.
