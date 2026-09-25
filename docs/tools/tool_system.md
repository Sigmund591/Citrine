# The Tool System

How tools are built, locked, and run.

## Overview

Citrine's tool system runs on two rules:

1. **Pydantic writes the schemas.** Every tool is a Python function decorated with `@toolbox.tool()`. We never write JSON Schema by hand.
2. **Locked by default.** Most tools are locked until the agent loads a specific skill. The default set only allows basic file reading and reasoning.

Tools run in-process through `ToolRegistry`.

---

## Where Things Live

```text
src/tools/
├── registry.py             ← ToolRegistry, tool decorators, JSON schema minification
├── workspace_context.py    ← WorkspaceContext, path sandbox
├── tool_executor.py        ← Facade re-exporting registry & workspace_context
├── tool_allowlist.py       ← DEFAULT_UNLOCKED_TOOLS (startup set)
├── code_intelligence.py    ← ASTManager (code exploration)
├── subprocess_utils.py     ← Async subprocess runner with timeouts
├── providers/
│   └── mcp_provider.py     ← External MCP server client
└── builtin/
    ├── file_ops.py          ← read_file, write_file, multi_edit, grep
    ├── code_ops.py          ← AST exploration & type_check_file
    ├── search_ops.py        ← list_skills, load_skill
    ├── memory_ops.py        ← past sessions & user profile facts
    ├── working_memory_ops.py ← per-iteration scratchpad
    ├── sys_ops.py           ← run_python_snippet, run_bash_command, final_answer
    └── web_ops.py           ← web_search, read_urls
```

### Dependency Flow

```text
@toolbox.tool() in builtin/*.py         MCP Servers (.citrine/workspace.yaml)
         │                                               │
         ▼                                               ▼
CitrineToolBox / ToolRegistry ◄────────────── MCPProvider (stdio ClientSession)
         │
         ├──► ToolRegistry.get_litellm_tools()
         │
         └──► ToolRegistry.dispatch()
                   ├──► O(1) in-process native execution
                   └──► Fallback to MCPProvider
```

---

## The Registry (`registry.py`)

### CitrineToolBox

We create one `CitrineToolBox` when the app starts. Every tool in `src/tools/builtin/` imports it and uses the `@toolbox.tool()` decorator. When Citrine starts, it finds all these files and registers the tools automatically.

### Tool States

You can turn tools on or off at runtime:

```python
reg.disable_tool("read_file")       # Disables tool from model visibility
reg.enable_tool("read_file")        # Restores tool visibility
reg.set_tool_state("grep", False)   # Toggle tool state
reg.disable_all_tools()             # Disables all unlocked tools EXCEPT final_answer

reg.disable_skill("arxiv")          # Blocks loading via load_skill()
reg.enable_skill("arxiv")           # Re-enables skill loading
```

> [!IMPORTANT]
> **The `final_answer` Exception:** You cannot disable `final_answer`. The model must always have a way to finish its turn.

### Shrinking Schemas

We shrink the Pydantic schemas before sending them to the LLM to save tokens:

1. Strip metadata like `title` and `default`.
2. Drop redundant `type: "object"`.
3. Resolve `$ref` pointers directly.
4. Flatten optional types.
5. Clean up nested properties.

### Running Tools (`dispatch`)

When the model calls a tool:

1. We check if the JSON is valid. If it's broken, we return a readable error instead of crashing.
2. We try to run it as a native Python tool.
3. If it's not native, we check if an external MCP server owns it.
4. If a tool throws an exception, we catch it and return `[ERROR] message` to the model. We never crash the loop.

### Human Approval

Before running dangerous tools (`run_bash_command`, file edits), we pause the loop and ask the user.

- For file edits, we show a diff preview.
- If the user rejects the tool, we return `[TOOL SKIPPED]`. This keeps the API history clean while blocking the action.

---

## The Workspace Context (`workspace_context.py`)

This is the security boundary. There is exactly one `WorkspaceContext` per process. It tracks the project root and current session.

**Rule:** Every file-touching tool must call `get_executor()._resolve_path(path)`. This prevents path traversal attacks (like `../../../etc/passwd`).

---

## Native vs. External MCP Tools

Citrine uses two kinds of tools:

- **Native Tools:** Fast, in-process Python functions that safely touch the workspace (`src/tools/builtin/`).
- **External Tools (MCP):** Connects to standard Model Context Protocol servers over stdio for things like Git or Docker (`src/tools/providers/mcp_provider.py`).

### MCP Provider Lifecycle

1. **Initialize:** Launches the external process and caches its available tools.
2. **Execute:** Calls the tool. If the server throws an error or the pipe breaks, we surface it gracefully as an actionable notice.
3. **Shutdown:** Cleanly closes the stdio channels.

---

## Built-in Tools

### Always Unlocked (Default Set)

These are available immediately at startup:

- **File Operations:** Basic read/write, batch editing (`multi_edit`), and content search (`grep`). We truncate large files to show just the top and bottom. We also block the model from editing system rules (`AGENTS.md`) or reading raw logs.
- **Skill Discovery:** `list_skills` and `load_skill` let the model find and unlock new tools.
- **Working Memory:** `update_working_memory` gives the model a scratchpad that doesn't consume its tool budget.
- **Web:** `web_search` and `read_urls`. We block local IPs (like 127.0.0.1) to prevent SSRF attacks.
- **Final Answer:** `final_answer` is how the model ends a turn.

### Locked Tools (Require Skills)

To save context space, these require loading a skill first:

- **Terminal:** `run_bash_command` and `run_python_snippet`.
- **Code Intelligence:** AST-based code exploration (`get_file_outline`, `find_function_references`).
- **Planning:** `plan` writes to `plan.md`.
- **Memory:** Search past sessions and update user facts.

---

## The Skill System

Skills expand what the agent can do without cluttering the default prompt.

### Structure

```text
skills/
├── creative/
│   └── ascii-art/
│       └── SKILL.md
└── research/
    └── arxiv/
        ├── SKILL.md
        └── scripts/
            └── search_arxiv.py
```

### The Playbook (`SKILL.md`)

Every skill has a markdown playbook. The YAML header tells the registry which tools to unlock:

```yaml
---
name: arxiv
description: "Search arXiv papers"
allowed-tools:
  - run_bash_command
  - read_urls
---
```

### The Flow

```text
Agent calls load_skill("arxiv")
    │
    ├──► Checks if skill is in .citrine/workspace.yaml
    ├──► Reads SKILL.md content
    ├──► Unlocks tools listed in "allowed-tools"
    └──► Returns the playbook text to the agent
```

> [!IMPORTANT]
> `load_skill` is the only way to unlock tools. Just reading `SKILL.md` with a file tool doesn't unlock anything.

### Workspace Manifest (`.citrine/workspace.yaml`)

Each workspace controls what Citrine can do via a manifest:

```yaml
skills:
  - name: code-intelligence
    description: "Codebase navigation"
    path: software-development/code-intelligence/SKILL.md

mcp:
  - name: filesystem
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/path"]
```

---

## Code Intelligence

AST tools let the model explore code without reading entire files. It uses Python's `ast` module or tree-sitter for other languages.

| Tool | Purpose |
| --- | --- |
| `get_project_outline()` | List classes and functions across the workspace |
| `get_file_outline(path)` | Detailed single-file map |
| `find_function_references(name)` | Find definitions and calls for a function |
| `find_class_references(name)` | Find definitions and instantiations for a class |
| `read_symbol(path, name)` | Extract the exact source code of a class or function |
| `get_imports(path)` | List imported modules |
| `get_imported_by(module)` | Find all files that import a module |
| `type_check_file(path)` | Run `ruff check` and `mypy` |

---

## Security Rules

| Mechanism | Protects Against |
| --- | --- |
| `_resolve_path()` | Escaping the workspace via `../` |
| Block writes to install dir | Agent breaking its own core code |
| System prompt blocking | Unwanted edits to `identity.md` or `FILE_TREE.md` |
| Read-only rule | Edits to `AGENTS.md`, `.git`, `.venv`, and `.github` |
| Command blocklist | `rm -rf`, `sudo`, and redirection `>` into `.git` |
| Python isolation | `run_python_snippet` uses `-I` and `unshare -rn` |
| Fetch limits | 5MB download limit and binary rejection |
| Subprocess timeouts | Hanging or frozen scripts |
| Human approval gate | Unsupervised shell commands or file edits |

---

## Authoring New Tools

1. **Create a file** in `src/tools/builtin/` or add to an existing one.
2. **Import the toolbox and executor:**

   ```python
   from src.tools.tool_executor import toolbox, get_executor
   from pydantic import Field
   from typing import Annotated
   ```

3. **Define the tool with explicit Pydantic annotations:**

   ```python
   @toolbox.tool(
       name="my_new_tool",
       description="Clear, concise description.",
   )
   async def my_new_tool(
       target: Annotated[str, Field(description="What this parameter means.")],
   ) -> str:
       executor = get_executor()
       resolved = executor._resolve_path(target)
       # ... do work ...
       return "[SYSTEM SUCCESS] Done."
   ```

4. **Lock or Unlock:**
   - Always-unlocked: Add it to `DEFAULT_UNLOCKED_TOOLS` in `tool_allowlist.py`.
   - Locked: Leave it out. Add it to a `SKILL.md`'s `allowed-tools` list instead.

### Conventions

- **Return strings, always.** `[SYSTEM SUCCESS]` or `[ERROR]`.
- **Never throw exceptions.**
- **Use `Annotated`** for descriptions so the model knows how to use the tool.
- **Use `_resolve_path`** for any file path.
- **Async is optional.**

## Running Subprocesses

All bash commands and shell scripts use `run_async_subprocess()` to guarantee hard timeouts and prevent zombie processes.
