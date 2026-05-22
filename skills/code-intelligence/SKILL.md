---
name: code-intelligence
description: >-
  Use when investigating codebase structure, mapping out files, reading code symbols, or modifying source code.
allowed-tools: get_file_outline get_imports get_imported_by read_symbol patch_file list_dir run_bash_command
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
metadata:
  author: "Citrine Core"
  version: "1.0.0"
---

# Code Intelligence Skill

This skill provides the execution protocols for exploring, understanding, and modifying codebases safely and efficiently.

## Instructions

1. **Mapping Before Reading**:
   - You are FORBIDDEN from using `read_file` blindly on large files.
   - Use `get_file_outline` on a specific file to map its classes and functions before reading it.
   - Use `get_imports` and `get_imported_by` to map dependencies before making sweeping architectural changes.
   - Instead of reading arbitrary file line ranges, you MUST use `read_symbol` to pull exact function/class definitions dynamically.

2. **Surgical Modifying**:
   - When editing code, use `patch_file` for surgical edits rather than rewriting the entire file.

3. **Deep Directory Mapping**:
   - Do NOT spam `list_dir` to map out deep directory structures recursively.
   - Instead, use `run_bash_command` with commands like `tree` or `find` to capture the entire structure efficiently in a single step.

## Codebase Environment Standards

- **Language & Runtime:** Python 3.11+
- **Architecture:** Async-First codebase structure (`asyncio`, native Textual coroutines). Do not introduce blocking synchronous calls.
- **Testing Standard:** Pytest. Always run `pytest` (using `run_bash_command`) to verify your code modifications before responding to the user.

## Boundaries & Safety

- **Workspace Confinement:** Do not modify or read files outside the active workspace directory.
- **Hidden Environments:** Hidden system paths or environment configuration folders (e.g. `.venv`, `.git`) are strictly off-limits.
- **Surgical Edits:** Verify edits via type-checking or running tests. Because changes are written directly to disk, act carefully as there is no automated rollback.
