# The Tool System

How tools are registered, locked, sandboxed, and dispatched.

## Core Rules

Citrine's tool execution pipeline follows three strict principles:

1. **Pydantic Defines Schemas:** Every tool is a typed Python function decorated with `@toolbox.tool()`. We never write JSON Schema by hand.
2. **Immutable Prefix via `call_tool`:** To preserve the KV cache prefix in local models, `ToolRegistry.get_litellm_tools()` emits an immutable schema array containing only the 10 baseline tools (`DEFAULT_UNLOCKED_TOOLS`). Dynamically unlocked tools run through the `call_tool` meta-dispatcher rather than mutating the schema array.
3. **Strict Path Sandboxing:** File operations cannot escape the project root. Tools resolve paths through `WorkspaceContext.resolve_file()` / `resolve_for_write()`, which share `_resolve_path()`.

---

## Architecture & Directory Layout

```text
src/tools/
├── registry.py             ← ToolRegistry (exposed as `toolbox` / `CitrineToolBox`), schema generation, and dispatch
├── tool_parser.py          ← Single source of truth for argument deserialization, unwrapping, and 5-tier XML parsing
├── workspace_context.py    ← WorkspaceContext sandboxing and path traversal defense
├── tool_allowlist.py       ← Single source of truth for DEFAULT_UNLOCKED_TOOLS (10 baseline tools)
├── subprocess_utils.py     ← Async subprocess runner with timeout enforcement
├── providers/
│   └── mcp_provider.py     ← Model Context Protocol (MCP) stdio client
└── builtin/
    ├── file_ops.py          ← read_file, write_file (creation, overwrite, edits), grep, diff generation
    ├── dispatch_ops.py      ← call_tool meta-dispatcher
    ├── code_ops.py          ← AST navigation and type checking
    ├── skill_ops.py         ← list_skills, load_skill
    ├── session_ops.py       ← list_past_sessions, read_past_session, search_past_sessions
    ├── user_profile_ops.py  ← manage_user_profile (USER.md mutations)
    ├── plan_ops.py          ← plan (session-scoped plan.md)
    ├── scratchpad_ops.py    ← Ephemeral scratchpad for intra-turn hypotheses
    ├── sys_ops.py           ← run_bash_command, run_python_snippet, get_env, list_workspaces, final_answer
    └── web_ops.py           ← SSRF-protected web search and URL reader
```

---

## Baseline Tools vs. Skill Unlocking

### Baseline Tools (`DEFAULT_UNLOCKED_TOOLS`)

At startup, the model receives exactly 10 active tools:

- `read_file`, `write_file`, `grep`: File reading, writing/editing, and pattern search.
- `update_scratchpad`: Per-iteration scratchpad notes (exempt from the turn tool budget).
- `list_skills`, `load_skill`: Discovers and unlocks specialized skill playbooks.
- `web_search`, `read_urls`: Web search and article fetching (blocks private IP ranges to prevent SSRF).
- `call_tool`: Meta-dispatcher for invoking dynamically unlocked tools.
- `final_answer`: Closes the turn and returns the result to the operator. Cannot be disabled.

#### Budget-Exempt Tools (`BUDGET_EXEMPT_TOOLS`)

`update_scratchpad` and `plan` are members of `BUDGET_EXEMPT_TOOLS`. They never decrement the turn tool budget (`TurnBudget`), allowing the agent to continuously take notes and structure plans without exhausting its iteration limits.

#### Conversational Mode Filtering (`CHAT_MODE_TOOLS`)

When running in conversational mode (`/chat`), code execution and file mutation tools are stripped. However, `CHAT_MODE_TOOLS` preserves access to both `final_answer` and `web_search`, allowing web research while disabling local workspace side effects.

### Dynamic Tools (`call_tool` Meta-Dispatcher)

Specialized capabilities (terminal commands, AST code exploration, session search) are locked behind skills.

When the agent calls `load_skill("terminal-ops")`, the skill's markdown playbook is returned into context. The playbook documents the tool parameters in markdown. To run the tool, the agent invokes:

```json
{
  "name": "call_tool",
  "arguments": {
    "name": "run_bash_command",
    "arguments": {
      "command": "pytest tests/ -q"
    }
  }
}
```

Because the LiteLLM tool schema array is never modified, the local engine's prompt prefix cache remains 100% warm.

### Skill Manifest & Resolution Hierarchy

`src.core.workspace_manifest` is the sole resolver for skill file paths (`resolve_skill_file()`), `SKILL.md` frontmatter tool policy parsing (`parse_skill_allowed_tools()`), and declared allowed tools (`get_skill_allowed_tools()`) across TUI, CLI, and Web.

When the agent invokes `load_skill`, Citrine evaluates locations in strict fallback order:

1. **Absolute path:** Used directly if specified and exists on disk.
2. **Workspace skill folder:** `<workspace_root>/.citrine/skills/<path>`
3. **Workspace relative path:** `<workspace_root>/<path>`
4. **Install skill folder:** `<install_dir>/skills/<path>`
5. **Install relative path:** `<install_dir>/<path>`

Once resolved, Citrine reads the playbook, parses the `allowed-tools` frontmatter via `parse_skill_allowed_tools()` to unlock runtime tools in `ToolRegistry`, and returns the markdown instructions directly into agent context. Specialized playbooks like `interactive-widgets` (`skills/creative/interactive-widgets/SKILL.md`) provide complete schemas and theme variable rules for charts, maps, and mini-apps without bloating the system prompt.

---

## Code Intelligence & AST Parsing (`code_ops.py` & `src.intelligence`)

Structural code exploration tools (`get_project_outline`, `get_file_outline`, `read_symbol`, `find_function_references`, `find_class_references`, `get_imports`, `get_imported_by`, `check_syntax`, `get_symbol_graph`) bypass raw file reads to conserve context window budget.

### Architecture & Engine Delegation

Tool bindings in `src/tools/builtin/code_ops.py` are thin async facades that dispatch via `asyncio.to_thread` directly into `WorkspaceContext.ast_manager` (`src.intelligence.ASTManager`).

- **Python stdlib AST:** Python files parse through Python's built-in `ast` module with zero external dependencies, in every install including the lean core.
- **Polyglot Tree-Sitter Engine:** JavaScript, TypeScript, Rust, Go, and C/C++ parse via `src.intelligence.tree_sitter_parser`, gated by the `citrine[intelligence]` extra. `is_ast_available()` in `src.core.probes` uses `importlib.util.find_spec` to check availability with no import side effects. Missing tree-sitter degrades cleanly at two layers: `code_ops` tools bail out when `WorkspaceContext` has no `ast_manager`, and `ASTManager` falls back per-file for non-Python sources, both returning the `AST_DISABLED_NOTICE` contract. No stray `ast.parse()` `SyntaxError` leaks to the model.
- **Thread-Local Parser Cache:** Tree-sitter parsers are cached in thread-local storage (`threading.local`), reusing initialized C parser structs across workspace files without lock contention or thread collisions.
- **Single-Pass Extraction:** Reference searches traverse syntax trees in a single pass, extracting definitions, call sites, and inheritance relationships concurrently.
- **Syntax Checks & Symbol Graphs:** `check_syntax` verifies source code syntax on disk or in-memory snippets (`SyntaxCheckResult`) without running external linters; `get_symbol_graph` builds structured semantic maps (`ASTSymbolGraph`) of definitions, imports, and relationships across supported languages.
- **Type Checking & Linting:** `type_check_file(path)` executes `ruff` and `mypy` against Python files. It automatically resolves binaries from the active runtime virtualenv, workspace `.venv/bin/`, or host PATH without manual path configuration.
- **Context Bounding:** Outlines cap output at 8,000 characters using `llm_utils.truncate_lines_middle()`, preserving head and tail signatures while injecting actionable hints to drill down into specific directories.

---

## File Operations & Diff Simulation (`file_ops.py`)

File operations separate simulation from disk writes:

- **Unified Edit Engine:** `apply_edits_to_content()` and `generate_unified_diff()` provide a single source of truth for patch simulation. Both Human-in-the-Loop approval previews and disk writes run through this identical code path to prevent preview divergence.
- **Decoupled Memory Sync:** Memory indexing and Git versioning are decoupled from file tools. When `write_file` touches `.citrine/memory/`, it delegates directly to `MemoryScribe.sync_memory_file()`. No subprocess calls or git CLI invocations exist in `file_ops.py`.
- **Protected Paths:** `check_path_protection()` blocks writes to injected system prompt files, `.citrine/prompts/`, `AGENTS.md`, and the `PROTECTED_READ_ONLY_DIRS` set from `src.core.paths` (`.git`, `.venv`, `venv`, `.github`). The agent can still read them.

---

## Human-in-the-Loop Gating (`hitl.py`)

Tools that run code or mutate state pass through `ToolApprovalGate`. `GATED_TOOLS` (`run_bash_command`, `run_python_snippet`) always gate. `FILE_EDIT_TOOLS` (`write_file`) gate unless `agent.gate_file_edits` is false. MCP tools gate unless `agent.gate_mcp_tools` is false.

1. Evaluates tool risk tier via `get_tool_risk_level()`: `high` for `GATED_TOOLS`, `medium` for file edits and MCP tools, `low` for everything else.
2. Generates unified diffs for file edits.
3. Constructs a typed `ApprovalRequest` contract (`call_id`, `tool_name`, `arguments`, `risk_level`, `target`, `diff`).
4. Suspends the ReAct loop and awaits operator confirmation via the UI bridge.
5. Consumes the operator's `ApprovalDecision` (`approved`, `reason`, `modified_args`). When the operator edits arguments, the loop re-resolves the target and updates the persisted turn in place before execution.
6. If rejected, returns `[TOOL SKIPPED]` directly to context.
7. Clean teardown: dangling approvals are cleared in `try/finally` blocks to prevent deadlock on turn aborts.

---

## Subprocess Execution & Sandboxing (`sys_ops.py`)

Citrine provides controlled host execution while applying layers of containment and validation:

### 1. Terminal Commands (`run_bash_command`)

- **Auto-Venv Activation:** If `.venv/bin/activate` or `venv/bin/activate` exists in the workspace, Citrine automatically prepends `source .venv/bin/activate &&` to the command.
- **Safety Policy Filtering:** A regex blocklist rejects `rm -f` variants, `sudo`, `mkfs`, `chmod`, `chown`, and `rm` or `>` redirects aimed at `.git`, `.citrine`, or `.venv`. It catches accidental slips, not adversarial input. The real containment boundary is the HITL approval gate.
- **Environment Sanitization:** Passes `get_sanitized_env()` to strip API tokens, secret keys, and credentials from subprocess inheritance.
- **Timeout:** Enforces a strict 30-second execution deadline.

### 2. Isolated Python Snippets (`run_python_snippet`)

- **Linux Kernel Network Isolation:** When `agent.block_python_network` is true, the snippet executes inside an unprivileged network namespace via `unshare -rn` (when supported on Linux), preventing any outbound network access.
- **Print-Only Script Interceptor:** Detects scripts containing only static `print()` statements (models attempting to use Python as a text-rendering engine) and rejects them with a system notice directing the model to use `final_answer`.
- **Gated:** Like bash, it needs operator approval before it runs.
- **Timeout & Cleanup:** 10-second timeout. Temporary scripts are safely deleted in `finally` blocks.

---

## Tool Deserialization & Parsing (`src/tools/tool_parser.py`)

Local or quantised models often fail to emit clean JSON tool calls, wrapping them in XML tags or embedding them in markdown.

### Tool Execution & Dispatch Contracts

ReAct tool dispatch uses typed schemas from `src.core.schemas`:

- **`ToolCall` & `SanitizedToolCall`:** Strict wire contracts for OpenAI-compatible function payloads. `_parsed_arguments` caches sanitized parameters in-process while stripping internal keys before disk persistence.
- **`ToolExecutionResult`:** Typed dataclass (`result`, `unlocked_tools`, `is_error`, `target`, `elapsed_ms`) governing structured tool execution output.

### Single Source of Truth for Deserialization

`tool_parser.sanitize_json_arguments()` is the sole deserializer for tool calls across Citrine. It sanitizes unescaped newlines, trailing commas, single-quoted JSON strings, and malformed arrays before dispatching to Python functions. Parsed payloads are cached on `_parsed_arguments` so downstream consumers never re-parse raw JSON strings.

### Dynamic Tool Unwrapping

`tool_parser.unwrap_tool_call()` extracts the underlying target tool and arguments when models invoke the `call_tool` meta-dispatcher. If `call_tool` was not invoked, it passes through the original tool name and parameters unchanged.

### 5-Tier Fallback Parsing

When native JSON function calling fails, `extract_xml_tools()` scans the output with two guards and three parse tiers:

1. **Blockquote Guard:** Ignores tool calls inside markdown quotes (`> ...`) to prevent executing quoted conversation examples.
2. **Fenced Code Guard:** Ignores tools inside code blocks (` ``` ... ``` `). The only exception is a fence tagged `final_answer`, which reasoning models use for terminal deliverables.
3. **Tier 1 (Wrapper JSON):** Parses `<tool_call>{"action": "..."}</tool_call>` patterns.
4. **Tier 2 (Hermes XML):** Parses `<function=name><parameter=key>value</parameter></function>` formats.
5. **Tier 3 (Generic XML):** Parses arbitrary nested XML parameter tags via ElementTree.

If argument deserialization fails after all parsing passes, a structured error notice is injected back into context, giving the model an immediate opportunity to self-correct.

---

## External Tools via Model Context Protocol (MCP)

Citrine connects to external MCP servers running over stdio (defined in `.citrine/workspace.yaml`):

```yaml
mcp:
  - name: postgres
    command: npx
    args: ["-y", "@modelcontextprotocol/server-postgres", "postgresql://localhost/db"]
```

`MCPProvider` spawns the external server process, retrieves its tool schemas, and routes execution through `ToolRegistry.dispatch()`. MCP calls are gated by default (see Human-in-the-Loop Gating). If the server terminates or fails, the error returns as a clean notice without crashing the agent loop.

---

## Authoring New Native Tools

1. Create a function in `src/tools/builtin/`.
2. Decorate with `@toolbox.tool()`:

```python
from typing import Annotated
from pydantic import Field
from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor

@toolbox.tool(
    name="my_custom_tool",
    description="Precise summary of what this tool accomplishes.",
)
async def my_custom_tool(
    target_path: Annotated[str, Field(description="Workspace-relative path to examine.")],
) -> str:
    executor = get_executor()
    resolved = executor.resolve_file(target_path)  # use resolve_for_write() for writes
    # Perform work safely
    return "[SYSTEM SUCCESS] Operation completed."
```

1. **Tool Allowlist:**
   - If the tool is always available, add it to `DEFAULT_UNLOCKED_TOOLS` in `src/tools/tool_allowlist.py`.
   - If the tool is specialized, keep it out of the allowlist and add it to the `allowed-tools` frontmatter of its respective `SKILL.md`. Document its arguments in the skill's `## Tool Documentation` section for `call_tool`.

---

## Related Documentation

- [Deferred Architecture & Postmortem](deferred_explorations.md): Evaluation of the pure-shell model, sandboxing considerations, and deferred proposals from the October 2026 tool unification session.
