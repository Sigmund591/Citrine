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
├── registry.py             ← ToolRegistry, CitrineToolBox singleton, tool decorators, dispatch, _clean_schema
├── workspace_context.py    ← WorkspaceContext (formerly ToolExecutor), path sandbox, session binding
├── tool_executor.py        ← Backward-compatible facade re-exporting registry & workspace_context
├── tool_allowlist.py       ← DEFAULT_UNLOCKED_TOOLS (canonical startup set)
├── code_intelligence.py    ← ASTManager (multi-language structural analysis)
├── subprocess_utils.py     ← Async subprocess runner with timeouts
├── providers/
│   └── mcp_provider.py     ← MCPProvider: external stdio MCP server client lifecycle
└── builtin/
    ├── __init__.py
    ├── file_ops.py          ← read_file, write_file, multi_edit, grep
    ├── code_ops.py          ← AST exploration (outlines, references, symbols, imports) & type_check_file
    ├── search_ops.py        ← list_skills, load_skill
    ├── memory_ops.py        ← list_past_sessions, read_past_session, search_past_sessions, add/replace/remove_user_profile_fact, plan
    ├── working_memory_ops.py ← update_working_memory (per-iteration scratchpad)
    ├── sys_ops.py           ← run_python_snippet, run_bash_command, get_env, final_answer, list_workspaces
    └── web_ops.py           ← web_search, read_urls
```

### Dependency Flow

```text
@toolbox.tool() in builtin/*.py         MCP Servers (.citrine/workspace.yaml)
         │                                               │
         ▼                                               ▼
CitrineToolBox / ToolRegistry ◄────────────── MCPProvider (stdio ClientSession)
         │
         ├──► ToolRegistry.get_litellm_tools()  → Minified JSON Schema via _clean_schema()
         │         │
         │         └──► Filters active tools: (unlocked - disabled) | {final_answer}
         │
         └──► ToolRegistry.dispatch()
                   ├──► O(1) in-process native tool execution
                   └──► Fallback to MCPProvider.execute()
```

---

## The Registry ([`registry.py`](src/tools/registry.py))

### The CitrineToolBox Singleton

A single `CitrineToolBox("Citrine Core Tools")` instance (aliased as `registry` and `toolbox`) is created at module load in [`src/tools/registry.py`](src/tools/registry.py):

```python
CitrineToolBox = ToolRegistry
registry = ToolRegistry("Citrine Core Tools")
toolbox = registry
```

Every tool module in `builtin/` imports this instance and decorates functions with `@toolbox.tool()`. When `discover_builtin_tools()` runs, it dynamically iterates all modules in `src/tools/builtin/` via `pkgutil.iter_modules()`, triggering the decorators and registering every tool directly with CitrineToolBox.

### `ToolRegistry` Internal State

`ToolRegistry` manages both native in-process tools and dynamic MCP tool providers:

- `_native_tools: dict[str, _ToolDef]`: Native tools registered via `@toolbox.tool()`. Stores the callable, dynamically created Pydantic argument model (`args_model`), and cached JSON schema.
- `_mcp_providers: list[MCPProvider]`: Registered external stdio MCP server clients.
- `_base_unlocked: set[str]`: Effective baseline unlocked set after applying workspace [`ToolPolicy`](src/core/workspace_manifest.py). Initialized from [`DEFAULT_UNLOCKED_TOOLS`](src/tools/tool_allowlist.py) and narrowed by `apply_tool_policy()`.
- `unlocked_tools: set[str]`: Mutable per-turn unlocked set. Skills expand this at runtime via `unlock_tool()`; `clear_discovered_tools()` reverts back to `_base_unlocked` between turns.
- `disabled_tools: set[str]`: Tools explicitly disabled by the user or UI toggles.
- `disabled_skills: set[str]`: Skills explicitly disabled in system settings.
- `_unlock_events: list[str]`: Buffer of tools newly unlocked during the turn, drained by the ReAct loop to record structured metadata on [`TurnEvent`](src/agents/session_log.py).

### Tool and Skill Enablement Controls

`ToolRegistry` provides fine-grained runtime controls for enabling and disabling tools and skills:

```python
reg.disable_tool("read_file")       # Disables tool from model visibility
reg.enable_tool("read_file")        # Restores tool visibility
reg.set_tool_state("grep", False)   # Toggle tool state
reg.disable_all_tools()             # Disables all unlocked tools EXCEPT final_answer
reg.enable_all_tools()              # Clears disabled_tools set

reg.disable_skill("arxiv")          # Blocks loading via load_skill()
reg.enable_skill("arxiv")           # Re-enables skill loading
reg.set_skill_state("arxiv", True)  # Toggle skill state
reg.disable_all_skills(all_skills)  # Bulk disable skills
reg.enable_all_skills()             # Clears disabled_skills set
```

> [!IMPORTANT]
> **The `final_answer` Immunity Invariant:** The `final_answer` tool can **never** be disabled. Calls to `disable_tool("final_answer")`, `set_tool_state("final_answer", False)`, or `disable_all_tools()` deliberately ignore `final_answer`. Furthermore, workspace tool policies (`mode: allow` or `mode: deny`) always preserve `final_answer`. The model must permanently retain the ability to cleanly terminate a turn.

### Schema Minification (`_clean_schema`)

To conserve context tokens and prevent model confusion, `ToolRegistry.get_litellm_tools()` aggressively optimizes the Pydantic-generated JSON schemas before passing them to LiteLLM:

```python
def _clean_schema(schema: Any, is_root: bool = False, defs: dict | None = None) -> Any:
```

The minification engine performs five key transformations:

1. **Metadata Stripping:** Discards framework bloat: `title`, `default`, and `$defs` metadata.
2. **Root Simplification:** Drops redundant top-level `type: "object"`.
3. **Reference Inlining:** Resolves internal `$ref` pointers directly against the root `$defs` dictionary, eliminating indirection.
4. **Optional Flattening:** Simplifies single-type `anyOf` optional blocks (e.g., `anyOf: [{"type": "string"}, {"type": "null"}]` is flattened directly into `{"type": "string"}`).
5. **Recursive Normalization:** Cleans nested object properties and list schemas recursively.

Active tool filtering ensures only currently authorized tools are emitted:

```python
active_tools = (self.unlocked_tools - self.disabled_tools) | {"final_answer"}
```

### Dispatch Pipeline (`dispatch`)

Tool execution is routed through `ToolRegistry.dispatch(name, args)`:

1. **Pre-Parsed Dictionary Input & Fallback:** Expects `args` as an already-parsed dictionary from `tool_parser.sanitize_json_arguments()`. For backwards compatibility with external callers, string inputs are deserialized; malformed JSON yields a descriptive `[TOOL ERROR] Invalid JSON arguments: ...` message.
2. **$O(1)$ Native Dispatch:** Checks `_native_tools` dictionary. If matched:
   - Validates arguments against the Pydantic `args_model`.
   - Invokes the callable (sync or async) with validated kwargs.
3. **MCP Provider Fallback:** If not found in native tools, iterates `_mcp_providers` checking `provider.tool_names`. If found:
   - Dispatches execution to `provider.execute(name, args)`.
4. **Uniform Error Containment:** All exceptions are caught and surfaced as formatted `[ERROR]` strings. Dispatch **never throws**, guaranteeing that execution errors remain actionable context for the ReAct loop rather than crashing the agent process.

### Human-in-the-Loop Approval & Diff Gating

Potentially destructive actions are intercepted by the ReAct loop before dispatch:

- **Gated Toolsets**:
  - `_GATED_TOOLS`: `run_bash_command`, `run_python_snippet`.
  - `_FILE_EDIT_TOOLS`: `write_file`, `multi_edit` (enabled when `config.agent.gate_file_edits: true`).
  - **MCP Tools**: External tools registered by MCP servers (enabled when `config.agent.gate_mcp_tools: true`, default `true`).
- **In-Memory Diff Simulation**: For file operations, `preview_file_operation(tool_name, args)` generates a unified diff or simulation error in memory without altering disk state.
- **Protocol Flow**: `request_tool_approval(call_id, tool_name, target, args, diff=diff_preview)` suspends execution. The TUI adapter auto-approves; the Web UI blocks on an `asyncio.Event` until the user sends `approval_response`.
- **Unified Tool Card UI**: In the Web UI, approval review is merged directly into `ToolTerminal` (`ToolBlock.approval`) rather than rendered as detached blocks. It features dynamic status cues (`⚡` Pending Review, `⚙` Running, `✓` Approved/Success in green, `✗` Rejected/Error in red), line metrics (`+N -M`), file badges (`[new !]`, `[Changes Accepted]`, `[New File Created]`), and expandable drawer tabs (`Diff` & `Execution Output`). Rejection renders a `🛡️ Changes Rejected (File Untouched)` shield notice.
- **Invariants on Rejection**: Rejections append a typed `[TOOL SKIPPED] User rejected execution.` stub to maintain strict OpenAI tool_call / tool response pairing.

---

## The Workspace Context ([`workspace_context.py`](src/tools/workspace_context.py))

### `WorkspaceContext` (and `ToolExecutor` alias)

The `WorkspaceContext` class (aliased as `ToolExecutor` for backward compatibility) is the **security boundary** that tools operate within. It is a module-level singleton — exactly one workspace context per process — so tools can reach it from any thread:

- `workspace_root`: The resolved project root. All relative paths are resolved against this.
- `install_dir`: The Citrine installation directory (where `skills/`, `identity.md`, etc. live).
- `session_id`: Scoped per async task via `session_scope(session_id, scribe=None)` and backed by `ContextVar`. In single-session environments (TUI, standalone scripts, tests), falls back to the mutation point `bind_session(session_id, scribe=None)`. Every caller that points the executor at a session — `main.py` (mount / home reset), `SessionController.load_session`, and `web/session.py` — goes through `bind_session` for fallback state, while `ReActAgent.execute_turn` scopes the active session via `session_scope`. This guarantees that concurrent sessions in the Web UI never collide when resolving `plan.md` or `working_memory.md`, while automatically propagating into `asyncio.to_thread` worker threads. When provided, the active `MemoryScribe` is bound/scoped to the context, and `get_session_dir()` defers to `scribe.session_dir` as the single authority for active session paths. Per-turn output folder routing is handled directly in `agent_loop.execute_turn`.
- `ast_manager`: The `ASTManager` instance for multi-language structural analysis.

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

- **Native Tools** ([`src/tools/builtin/`](src/tools/builtin/)) run entirely in-process for zero-latency execution and deep workspace integration, managed directly by `ToolRegistry`.
- **External Tools** (Git, Docker, filesystem, external APIs) are dynamically loaded from standard MCP servers over stdio using the official Python `mcp` SDK, managed by [`MCPProvider`](src/tools/providers/mcp_provider.py).

This gives Citrine the best of both worlds: strict in-process control over workspace safety with $O(1)$ dispatch, while effortlessly scaling its capabilities via the open-source MCP ecosystem.

### Stdio MCP Provider Lifecycle ([`src/tools/providers/mcp_provider.py`](src/tools/providers/mcp_provider.py))

External MCP servers are integrated via the `MCPProvider` client class:

```python
class MCPProvider:
    def __init__(self, name: str, command: str, args: list[str]): ...
```

1. **Initialization (`initialize`):**
   - Launches the external process using `mcp.client.stdio.stdio_client` with `StdioServerParameters(command, args)`.
   - Establishes a `ClientSession(read, write)` and initializes the protocol handshake.
   - Calls `session.list_tools()` to discover available tools and caches them as `MCPToolDef(name, description, parameters)`.
   - Signals a readiness event (with a 30s timeout guard) so `ToolRegistry` can concurrently await all servers via `asyncio.gather()`.

2. **Execution (`execute`):**
   - Invokes `session.call_tool(name, arguments=args)`.
   - Formats content payloads into clean strings: extracts text from `content.text` and marks binary/unhandled payloads as `[Non-text content: ...]`.
   - Surfaces server errors: if `result.isError` is true, prefixes the payload with `[MCP ERROR]`.
   - Recovers gracefully from severed pipes: catches `BrokenPipeError` or `ConnectionError` and returns an actionable notice advising server restart.

3. **Graceful Teardown (`shutdown`):**
   - Triggers an internal `_stop_event`, cleanly closing the stdio client channels and awaiting process termination.

---

## Built-in Tool Domains

*Note: The exact schema and capabilities of each tool are maintained as single sources of truth in their respective Python files under [`src/tools/builtin/`](src/tools/builtin/). What follows are the architectural and opinionated design decisions for these tool domains, rather than duplicate API documentation.*

### Always Unlocked (Default Set — 10 Core Tools)

Defined canonically in [`DEFAULT_UNLOCKED_TOOLS`](src/tools/tool_allowlist.py), these 10 tools form the ultra-lean capability baseline available at turn startup before any skills are loaded:

#### File Operations ([`file_ops.py`](src/tools/builtin/file_ops.py))

- **Atomic file operations (`read_file`, `write_file`):** Dedicated, single-purpose tools with flat schemas eliminate conditional parameters and cognitive overhead for smaller models.
- **Batched Atomic Editing (`multi_edit`):** `multi_edit` validates all search/replace blocks atomically in memory before writing to disk, producing a single unified diff and saving iteration budget. All file modifications are consolidated on `multi_edit`.
- **Dedicated Content Grep (`grep`):** `grep` performs regex or substring content searches across files and directories, returning line numbers and configurable surrounding context lines without requiring follow-up reads. Employs an early-exit pre-filter check that tests for query occurrence before splitting files into lines, avoiding unnecessary string allocations across non-matching files. All content searches are consolidated on `grep`. Direct searches against `.citrine/sessions` and `.citrine/logs` are strictly blocked to prevent context token flooding; historical session retrieval is routed through the `session-recall` skill.
- **Smart Context Truncation:** Centralized in `llm_utils.truncate_lines_middle`, `read_file` uses a budget-aware "Top & Tail" approach. It ensures large files don't exceed `agent.max_tool_result_chars` by extracting the top ~45%, the bottom ~45%, and injecting an actionable `<system_notice>` stub with exact line ranges and command syntax so the agent can query the missing middle. It also prepends line numbers so the model can orient itself for edits.
- **System prompt files read-blocked:** `identity.md`, `FILE_TREE.md`, etc., return an error explaining the content is already in the system prompt. Both `_is_system_prompt` and `_is_read_only` resolve symlink targets (`Path.resolve()`) to prevent symlink aliasing bypasses.
- **Read-Only Rule & Infrastructure Protection (`_is_read_only`):** Critical governance files (`AGENTS.md`), internal version control metadata (`.git`), virtual environment trees (`.venv`, `venv`), CI workflows (`.github`), and system prompts (`.citrine/prompts`) are marked read-only. Symlink targets are resolved to their canonical real paths before evaluation so symbolic links cannot alias read-only files. The agent may inspect these files via `read_file` for repository state and rule discovery, but modification attempts via `write_file`, `multi_edit`, or `preview_file_operation` are strictly rejected.
- **Write Path Separation & Path Traversal Guard (`resolve_for_write`):** In [`WorkspaceContext`](src/tools/workspace_context.py), path resolution differentiates between read access (`resolve_file`) and write access (`resolve_for_write`). Paths escaping the workspace root strictly raise `ValueError` path traversal rejections. While non-destructive read operations on Citrine installation files or virtual environment assets inside the workspace are permitted, `resolve_for_write` strictly raises access denial on attempts to alter runtime installation files.
- **Interactive File Edit Previews (`preview_file_operation`):** When `agent.gate_file_edits` is enabled, mutations from `write_file` and `multi_edit` undergo in-memory simulation via `preview_file_operation()` before writing to disk. This produces a unified diff preview for user review in the HITL approval card and surfaces simulation errors immediately without touching files.
- **Git-versioned memory commits:** Any write/patch/delete to files under `.citrine/memory/` triggers an automatic `_maybe_commit_memory()` call, rebuilding `MEMORY.md` and committing changes when `memory.git_versioning` is enabled.

#### Skill Discovery ([`search_ops.py`](src/tools/builtin/search_ops.py))

- **`list_skills` / `load_skill`:** Discover and unlock capability packs declared in `.citrine/workspace.yaml`. Loading a skill dynamically unlocks its `allowed-tools` in the `ToolRegistry` for the current turn. Replays automatically at subsequent turns via structured event metadata.

#### Working Memory Operations ([`working_memory_ops.py`](src/tools/builtin/working_memory_ops.py))

- **Per-Iteration Scratchpad (`update_working_memory`):** Allows the agent to read/write scratch notes during multi-step tasks (hypotheses, intermediate results, ruled-out ideas) across `append`, `replace`, and `clear` modes.
- **Tail-Preserving Truncation:** Caps content at 4000 characters, retaining the most recent notes (`[-4000:]`) when truncated.
- **Budget Exemption:** Dispatched without consuming the per-turn 15-tool execution budget.
- **Continuous Injection:** Re-read and injected directly into the system prompt block `<working_memory>` on every ReAct iteration.

#### Web Operations ([`web_ops.py`](src/tools/builtin/web_ops.py))

- **Explicit Tools:** `web_search` and `read_urls` are separated so the model has explicit, easily selectable capabilities rather than struggling with abstract enum flags.
- **Parallel fetching:** `read_urls` fetches up to 5 URLs concurrently via `asyncio.gather()`.
- **Trafilatura extraction:** Extracts main content with fallback to regex stripping; binary content is rejected.
- **Context protection:** Hard truncation aligned with the global `agent.max_tool_result_chars` budget (default 12,000 characters) per URL and a 5MB download limit.
- **SSRF & Protocol Defense:** `_fetch_url` enforces strict security boundaries before and during network requests:
  - *Scheme Allowlist:* Only `http` and `https` schemes are accepted; local file protocols (`file://`), `ftp://`, `gopher://`, and other schemes are rejected immediately.
  - *DNS Pre-Resolution & IP Filtering:* Resolves hostnames to IP addresses prior to connecting and blocks loopback (`127.0.0.0/8`, `::1`), private RFC1918 networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local addresses (`169.254.0.0/16`, `fe80::/10`), multicast, reserved, and cloud metadata services (`169.254.169.254`, `metadata.google.internal`, `fd00:ec2::254`).
  - *Connection Pinning & Anti-DNS-Rebinding (`SafeHTTPConnection`, `SafeHTTPSConnection`):* Custom connection handlers pin the underlying TCP socket directly to the pre-validated IP literal via `safe_create_connection()`, preventing Time-of-Check to Time-of-Use (TOCTOU) DNS rebinding attacks while preserving TLS SNI and certificate validation on HTTPS connections.
  - *Safe Redirect Validation (`SafeRedirectHandler`):* Employs a custom `urllib.request.HTTPRedirectHandler` that re-validates scheme and destination IP address on every HTTP redirect hop, re-routing connections through `SafeHTTP(S)Handler` to prevent open-redirect SSRF bypasses.

#### Terminal Finalizer ([`sys_ops.py`](src/tools/builtin/sys_ops.py))

- **Identity tool for `final_answer`:**
  - Signature: accepts `content: str` (the complete markdown response) and `next_steps: list[str]` (optional actionable follow-up actions rendered as UI buttons).
  - Terminal Attractor: The function body simply returns `"SUCCESS"` while the ReAct loop intercepts the parameters directly. Reasoning models often compose entire answers in `<think>` blocks; the structured schema of `final_answer` acts as an inescapable format attractor.
  - Fallback Auto-Synthesis: When reasoning models terminate with conversational text without calling `final_answer`, the ReAct loop automatically synthesizes a matching `final_answer` protocol event and runs `extract_suggested_next_steps` to parse actionable suggestions or closing questions into interactive UI buttons, ensuring UI delivery and tool pairing invariants are never broken.
  - Immune to disabling: Cannot be disabled by policy or manual tool toggles. Always unlocked across all turns and modes.

---

### Locked Tools (Require Skill Loading)

To minimize the Attention Tax on smaller (<12B) models and preserve prompt cache capacity, all execution, code intelligence, planning, episodic recall, and user profile mutation tools are gated behind on-demand skills:

#### Terminal & System Execution (`terminal-ops`, `version-control`)

- **`run_bash_command`**: Runs workspace-confined bash commands. Features virtual environment auto-sourcing, regex safety blocks (blocking `rm -rf`, `sudo`, `chmod`, `mkfs`, deletion of `.git`/`.citrine`/`.venv`, and shell redirections `>` targeting `.git`, `.citrine`, or `.venv`), and Human-in-the-Loop approval gating. Note that while `get_sanitized_env()` strips sensitive credentials (`TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `AUTH`, `URL`, `URI`, `ENDPOINT`, `CONNECTION`, while preserving `CURL_CA_BUNDLE`) from child process environments, processes executing under the user's host UID retain access to `/proc` and host resources; Citrine's primary security containment boundary for host shell execution is therefore the Human-in-the-Loop (HITL) approval gate.
- **`run_python_snippet`**: Runs sandboxed Python code in isolated mode (`sys.executable -I`). Network access is isolated via `unshare -rn` when supported by the host Linux kernel (logging an actionable warning if unsupported). Includes a Print-Only Script Interceptor (`_is_print_only_script`) to prevent model output abuse.
- **`get_env`**: Returns environment variables visible to the sandbox with sensitive token/key/URL masking.
- **`list_workspaces`**: Lists active workspace roots known to the Citrine daemon.

#### Code Intelligence (`code-intelligence`)

- AST-based structural analysis tools in [`code_ops.py`](src/tools/builtin/code_ops.py): `get_file_outline`, `get_project_outline`, `read_symbol`, `find_function_references`, `find_class_references`, `get_imports`, `get_imported_by`, `type_check_file`.

#### Task Planning (`plan`, `writing-plans`)

- **`plan`**: Writes structured operational roadmaps to `.citrine/sessions/{session_id}/plan.md`. Exempt from the 15-tool execution budget.

#### Session Retrieval (`session-recall`)

- **`search_past_sessions`**: Fast full-text keyword search across past conversational turns using SQLite FTS5 with bracketed snippet highlights.
- **`list_past_sessions`**: Enumerates past session IDs, turn counts, and prompt titles (blind to active session).
- **`read_past_session`**: Reads full conversation history, plan, and artifact metadata for a specific prior session.

#### User Profile Curation (`user-profile`)

- **`add_user_profile_fact`**: Appends an enduring fact or preference to `.citrine/memory/USER.md`.
- **`replace_user_profile_fact`**: Updates an existing fact by substring matching.
- **`remove_user_profile_fact`**: Removes an existing fact by unique substring matching.
- *Note:* Reading `USER.md` requires no tools; it is automatically injected into the system prompt at Level 0.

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

**`allowed-tools:` marker** (optional): Declared in the `---` YAML frontmatter of `SKILL.md` (as a YAML list or space/comma-separated string), parsed formally via `workspace_manifest.parse_skill_allowed_tools()`:

```yaml
---
name: arxiv
description: Academic research skill
allowed-tools:
  - run_bash_command
  - fetch_urls
---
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
    ├──► Parses "allowed-tools:" frontmatter via workspace_manifest.parse_skill_allowed_tools()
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

## Code Intelligence ([`code_intelligence.py`](src/tools/code_intelligence.py) & [`code_ops.py`](src/tools/builtin/code_ops.py))

The `ASTManager` provides structural analysis without reading full file contents, exposed directly to the model as built-in tools in [`src/tools/builtin/code_ops.py`](src/tools/builtin/code_ops.py) when the `code-intelligence` skill is unlocked. Python is parsed with the stdlib `ast` module; JavaScript, TypeScript, TSX, Rust, Go, and C/C++ are parsed with tree-sitter via [`src/utils/lang_parse.py`](src/utils/lang_parse.py). If the tree-sitter packs are not installed, the system degrades gracefully to Python-only.

### Capabilities

| Tool / Method | Purpose |
| --- | --- |
| `get_project_outline()` | Walk every supported source file and list `CLASS: name` / `FUNC: name(args)` across the workspace |
| `get_file_outline(path)` | Detailed single-file map: imports, classes with methods, function signatures |
| `find_function_references(func_name)` | Find `[DEF]` and `[CALL]` sites for a specific function across the project |
| `find_class_references(class_name)` | Find `[DEF]`, `[INHERIT]`, and `[INSTANTIATE]` sites for a class |
| `read_symbol(path, symbol_name)` | Extract exact source code of a specific class or function with line numbers |
| `get_imports(path)` | List all modules that the target file imports |
| `get_imported_by(module)` | Find all workspace files that import the target module |
| `type_check_file(path)` | Run `ruff check` and `mypy` on a specific file to detect syntax and type errors |

### Design Philosophy

These tools exist to reduce context window consumption. Instead of reading a 400-line file to inspect a single function, `read_symbol` extracts exactly the relevant lines. Instead of grepping for a class name and sifting through noisy comment hits, `find_class_references` uses Python's AST to distinguish definitions from instantiations from class inheritance.

All Python AST operations use `iter_ast_trees()` from [`src/utils/file_utils.py`](src/utils/file_utils.py), which yields `(path, tree_or_error)` pairs — parse errors are captured per-file rather than crashing the whole operation. Non-Python languages go through `lang_parse.parse_file()`, which returns `None` per-file on failure, with languages cached process-wide and missing packs logged once at debug level.

---

## Security Model

### Layers

| Layer | Mechanism | Protects Against |
| --- | --- | --- |
| **Path traversal** | `_resolve_path()` checks `is_relative_to(workspace_root)` | Escaping the workspace via `../` |
| **System file protection** | `resolve_for_write()` blocks writes/edits to installation directory | Agent corrupting its own core code while allowing non-destructive reads |
| **Prompt file blocking** | `_is_system_prompt()` check on read/write/patch | Redundant token waste and unauthorized prompt edits |
| **Rule & infrastructure immutability** | `_is_read_only()` check blocks write/patch to `AGENTS.md`, `.git`, `.venv`, `.github`, and `.citrine/prompts` | Agent tampering with or deleting its operational rulebook, git history, or environment |
| **Command blocklist & redirection shield** | `run_bash_command` regex check rejects `rm -rf`, `sudo`, `mkfs`, deletions and `>` redirections into `.git`, `.citrine`, `.venv` | Destructive shell execution, repository corruption, and hook tampering |
| **Directory blocklist** | File deletion rejects paths containing `.git`, `.citrine` | Corrupting critical workspace and versioning data |
| **Env masking & Credential Minimization** | `get_sanitized_env()` strips sensitive keys from subprocesses; host containment governed by HITL gate | Accidental credential leakage into subprocess logs/outputs |
| **Tool locking** | `unlocked_tools` filtered dynamically in `ToolRegistry` | Uncontrolled tool access without playbook context |
| **Print-only interception** | `_is_print_only_script()` short-circuits text-only `print()` scripts | Wasted tool iteration budget and unnecessary subprocess execution |
| **Python isolation** | `run_python_snippet` uses `-I` flag and `unshare -rn` | Site-package pollution, env variable injection, network exfiltration |
| **Venv auto-sourcing** | `run_bash_command` automatically sources `.venv` or `venv` | Missing dependencies and host environment discrepancies |
| **Termination immunity** | `final_answer` is permanently immune to all disable toggles/policies | Agent becoming trapped in an inescapable non-terminal state |
| **Download limits** | 5MB fetch limit, binary type rejection in `web_ops.py` | Memory exhaustion and processing unsafe content |
| **Subprocess timeouts** | 10s (Python), 30s (bash), 10-20s (git/type check) | Hanging processes and frozen worker threads |
| **HITL approval gate** | `_GATED_TOOLS` + `_FILE_EDIT_TOOLS` in `ReActAgent` + `AgentUIBridge.wait_for_approval()` | Unsupervised execution of shell commands, code snippets, and unreviewed file modifications |

---

## Authoring New Tools

### Step-by-Step

1. **Create a new file** in [`src/tools/builtin/`](src/tools/builtin/) or add to an existing one.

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

## Subprocess Utilities ([`subprocess_utils.py`](src/tools/subprocess_utils.py))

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
