---
name: code-intelligence
description: Use when investigating codebase structure, mapping out files, reading code symbols, or modifying source code.
allowed-tools: get_project_outline find_function_references find_class_references get_file_outline get_imports get_imported_by read_symbol type_check_file read_file write_file multi_edit run_bash_command check_syntax get_symbol_graph
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  author: "Citrine Core"
  version: "1.0.0"
  citrine:
    tags: [codebase, refactoring, navigation, static-analysis, multi-language, python, typescript, javascript, rust, go, c, cpp]
    related_skills: [writing-plans]
---

# Code Intelligence Skill

## Overview

This skill provides the execution protocols for exploring, understanding, and modifying codebases safely and efficiently. It ensures you perform targeted, surgical edits rather than monolithic rewrites, and maps structural dependencies prior to making alterations.

## Supported Languages for Structural Tools

- **Python:** Parsed via stdlib `ast`.
- **JavaScript, TypeScript, TSX, Rust, Go, C, C++:** Parsed via `tree-sitter` (when language packs are present; degrades gracefully if unavailable).
- **Multi-language tools:** `get_project_outline`, `get_file_outline`, `read_symbol`, `get_imports`, `get_imported_by`, `find_function_references`, `find_class_references`, `check_syntax`, `get_symbol_graph`.
- **Python-only tools:** `type_check_file` (runs `ruff` and `mypy`).

## When to Use

Use this skill when:

- Investigating codebase structure or mapping out files.
- Reading specific class/function symbols.
- Modifying or refactoring source code.
- Checking codebase dependencies and imports.
- Validating code syntax or type safety with `check_syntax` or `type_check_file`.
- Analyzing semantic relationships (calls, inheritance, containment) with `get_symbol_graph`.

Do not use this skill for:

- Standard web searches or documentation lookups (use `web-research` instead).
- Writing non-code text or design specifications.

## Codebase Environment Standards

- **Language & Runtime:** Multi-language. Respect the workspace's target language, runtime, and concurrency patterns (e.g. `asyncio` for Citrine).
- **Testing Standard:** Always run the project's native test runner (e.g., `pytest`, `cargo test`, `npm test`, `go test`) using `run_bash_command` to verify your code modifications before concluding your turn.

## Boundaries & Safety

- **Workspace Confinement:** Do not modify or read files outside the active workspace directory.
- **Hidden Environments:** Hidden system paths or environment configuration folders (e.g. `.venv`, `.git`) are strictly off-limits.
- **Surgical Edits:** Verify edits via syntax-checking (`check_syntax`), type-checking (`type_check_file`), or running tests. Because changes are written directly to disk, act carefully as there is no automated rollback.

## Common Pitfalls

1. **Reading large files blindly**: Causes token waste and context pollution. Always run `get_file_outline` or use grep/search tools first.
2. **Rewriting entire files**: Introducing unnecessary edits can cause syntax errors or destroy untracked work. Use precise patches.
3. **Omitting test execution**: Making modifications without running tests risks regression bugs. Always run tests after code changes.

## Verification Checklist

- [ ] File outlines or symbol graphs verified before deep reads.
- [ ] Code modifications performed surgically.
- [ ] Syntax and type safety verified via `check_syntax` or `type_check_file`.
- [ ] Native test suite executed successfully with no regression failures.
- [ ] Hidden paths and environment files ignored.

## Codebase Navigation & Modification Protocols

<success_criteria>

- You have mapped file classes and functions using `get_file_outline` or `get_symbol_graph` before reading their contents.
- You have mapped dependencies using `get_imports` and `get_imported_by` prior to making architectural changes.
- You have pulled exact function and class definitions dynamically using `read_symbol`.
- You have made surgical, targeted edits using `multi_edit`.
- You have verified syntax and typing with `check_syntax` or `type_check_file` after code modifications.
- You have captured directory structures efficiently using `run_bash_command` (e.g. `find`) in a single step.
</success_criteria>

<failure_conditions>

- You blindly executed `read_file` on a large file without mapping its outline first.
- You read arbitrary file line ranges instead of pulling specific symbols.
- You recursively spammed file reads to map the project tree.
- You rewrote an entire file instead of using surgical edits.
- You introduced syntax or type errors that could have been caught by `check_syntax` or `type_check_file`.
</failure_conditions>

## Tool Documentation

To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`get_project_outline`**

- Description: Return a structural map of classes and functions across the project or target directory.
- Arguments: `{"target_dir": "string (optional, default empty for project root)"}`
- Usage: `call_tool(name="get_project_outline", arguments={"target_dir": "src/"})`

**`get_file_outline`**

- Description: Get the structural outline (classes, functions, methods, imports) of a source file.
- Arguments: `{"path": "string"}`
- Usage: `call_tool(name="get_file_outline", arguments={"path": "src/tools/registry.py"})`

**`read_symbol`**

- Description: Read the full source code of a specific class or function.
- Arguments: `{"path": "string", "symbol_name": "string"}`
- Usage: `call_tool(name="read_symbol", arguments={"path": "src/tools/registry.py", "symbol_name": "ToolRegistry"})`

**`get_imports`**

- Description: Get all modules that the target file imports.
- Arguments: `{"path": "string"}`
- Usage: `call_tool(name="get_imports", arguments={"path": "src/tools/registry.py"})`

**`get_imported_by`**

- Description: Find all files in the workspace that import the target module.
- Arguments: `{"module": "string"}`
- Usage: `call_tool(name="get_imported_by", arguments={"module": "src.tools.tool_allowlist"})`

**`find_function_references`**

- Description: Search the codebase for definitions and calls of a specific function.
- Arguments: `{"func_name": "string"}`
- Usage: `call_tool(name="find_function_references", arguments={"func_name": "get_litellm_tools"})`

**`find_class_references`**

- Description: Search the codebase for definitions, inheritance, and instantiations of a specific class.
- Arguments: `{"class_name": "string"}`
- Usage: `call_tool(name="find_class_references", arguments={"class_name": "ToolRegistry"})`

**`type_check_file`**

- Description: Run ruff lint checking and mypy type checking on a specific Python file. Binaries are automatically resolved from the active virtualenv, workspace `.venv`, or system PATH.
- Arguments: `{"path": "string"}`
- Usage: `call_tool(name="type_check_file", arguments={"path": "src/agents/agent_loop.py"})`

**`run_bash_command`**
 
- Description: Execute a bash command in the workspace (e.g. running tests or linters).
- Arguments: `{"command": "string"}`
- Usage: `call_tool(name="run_bash_command", arguments={"command": "pytest tests/"})`

**`check_syntax`**

- Description: Verify source code syntax for Python or tree-sitter supported languages on disk or for an in-memory snippet.
- Arguments: `{"path": "string", "code": "string (optional)"}`
- Usage: `call_tool(name="check_syntax", arguments={"path": "src/tools/registry.py"})`

**`get_symbol_graph`**

- Description: Extract a semantic AST symbol graph showing definitions, imports, and relationships for a source file.
- Arguments: `{"path": "string"}`
- Usage: `call_tool(name="get_symbol_graph", arguments={"path": "src/tools/registry.py"})`

