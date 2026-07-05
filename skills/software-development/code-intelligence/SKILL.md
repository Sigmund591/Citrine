---
name: code-intelligence
description: Use when investigating codebase structure, mapping out files, reading code symbols, or modifying source code.
allowed-tools: get_project_outline find_function_references find_class_references get_file_outline get_imports get_imported_by read_symbol patch_file apply_edits type_check_file file_system_op run_bash_command
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
metadata:
  author: "Citrine Core"
  version: "1.0.0"
  citrine:
    tags: [codebase, refactoring, navigation, static-analysis, python]
    related_skills: [writing-plans]
---

# Code Intelligence Skill

## Overview

This skill provides the execution protocols for exploring, understanding, and modifying codebases safely and efficiently. It ensures you perform targeted, surgical edits rather than monolithic rewrites, and maps structural dependencies prior to making alterations.

## When to Use

Use this skill when:

- Investigating codebase structure or mapping out files.
- Reading specific class/function symbols.
- Modifying or refactoring source code.
- Checking codebase dependencies and imports.

Do not use this skill for:

- Standard web searches or documentation lookups (use `web-research` instead).
- Writing non-code text or design specifications.

## Codebase Navigation & Modification Protocols

### 1. Mapping Before Reading

- You are **FORBIDDEN** from using `file_system_op` (action="read") blindly on large files.
- Use `get_file_outline` on a specific file to map its classes and functions before reading it.
- Use `get_imports` and `get_imported_by` to map dependencies before making sweeping architectural changes.
- Instead of reading arbitrary file line ranges, you **MUST** use `read_symbol` to pull exact function/class definitions dynamically.

### 2. Surgical Modifying

- When editing code, use `patch_file` (or `replace_file_content`) for surgical edits rather than rewriting the entire file.

### 3. Deep Directory Mapping

- Do **NOT** spam `file_system_op` (action="list") to map out deep directory structures recursively.
- Instead, use `codebase_search` (with action="path_glob") to capture the entire structure efficiently in a single step, rather than running arbitrary bash commands.

## Codebase Environment Standards

- **Language & Runtime:** Python 3.11+
- **Architecture:** Async-First codebase structure (`asyncio`, native Textual coroutines). Do not introduce blocking synchronous calls.
- **Testing Standard:** Pytest. Always run `pytest` (using `run_bash_command`) to verify your code modifications before responding to the user.

## Boundaries & Safety

- **Workspace Confinement:** Do not modify or read files outside the active workspace directory.
- **Hidden Environments:** Hidden system paths or environment configuration folders (e.g. `.venv`, `.git`) are strictly off-limits.
- **Surgical Edits:** Verify edits via type-checking or running tests. Because changes are written directly to disk, act carefully as there is no automated rollback.

## Common Pitfalls

1. **Reading large files blindly**: Causes token waste and context pollution. Always run `get_file_outline` or use `codebase_search` first.
2. **Rewriting entire files**: Introducing unnecessary edits can cause syntax errors or destroy untracked work. Use precise patches.
3. **Omitting test execution**: Making modifications without running `pytest` risks regression bugs. Always run tests after code changes.

## Verification Checklist

- [ ] File outline maps verified before deep reads.
- [ ] Code modifications performed surgically.
- [ ] Pytest suite executed successfully (`pytest`) with no regression failures.
- [ ] Hidden paths and environment files ignored.
