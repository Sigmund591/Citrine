---
name: code-intelligence
description: Use when investigating codebase structure, mapping out files, reading code symbols, or modifying source code.
allowed-tools: get_project_outline find_function_references find_class_references get_file_outline get_imports get_imported_by read_symbol type_check_file read_file write_file multi_edit run_bash_command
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
- **Multi-language tools:** `get_project_outline`, `get_file_outline`, `read_symbol`, `get_imports`, `get_imported_by`, `find_function_references`, `find_class_references`.
- **Python-only tools:** `type_check_file` (runs `ruff` and `mypy`).

## When to Use

Use this skill when:

- Investigating codebase structure or mapping out files.
- Reading specific class/function symbols.
- Modifying or refactoring source code.
- Checking codebase dependencies and imports.

Do not use this skill for:

- Standard web searches or documentation lookups (use `web-research` instead).
- Writing non-code text or design specifications.

## Codebase Environment Standards

- **Language & Runtime:** Multi-language. Respect the workspace's target language, runtime, and concurrency patterns (e.g. `asyncio` for Citrine).
- **Testing Standard:** Always run the project's native test runner (e.g., `pytest`, `cargo test`, `npm test`, `go test`) using `run_bash_command` to verify your code modifications before concluding your turn.

## Boundaries & Safety

- **Workspace Confinement:** Do not modify or read files outside the active workspace directory.
- **Hidden Environments:** Hidden system paths or environment configuration folders (e.g. `.venv`, `.git`) are strictly off-limits.
- **Surgical Edits:** Verify edits via type-checking or running tests. Because changes are written directly to disk, act carefully as there is no automated rollback.

## Common Pitfalls

1. **Reading large files blindly**: Causes token waste and context pollution. Always run `get_file_outline` or use grep/search tools first.
2. **Rewriting entire files**: Introducing unnecessary edits can cause syntax errors or destroy untracked work. Use precise patches.
3. **Omitting test execution**: Making modifications without running tests risks regression bugs. Always run tests after code changes.

## Verification Checklist

- [ ] File outline maps verified before deep reads.
- [ ] Code modifications performed surgically.
- [ ] Native test suite executed successfully with no regression failures.
- [ ] Hidden paths and environment files ignored.

## Codebase Navigation & Modification Protocols

<success_criteria>

- You have mapped file classes and functions using `get_file_outline` before reading their contents.
- You have mapped dependencies using `get_imports` and `get_imported_by` prior to making architectural changes.
- You have pulled exact function and class definitions dynamically using `read_symbol`.
- You have made surgical, targeted edits using `multi_edit`.
- You have captured directory structures efficiently using `run_bash_command` (e.g. `find`) in a single step.
</success_criteria>

<failure_conditions>

- You blindly executed `read_file` on a large file without mapping its outline first.
- You read arbitrary file line ranges instead of pulling specific symbols.
- You recursively spammed file reads to map the project tree.
- You rewrote an entire file instead of using surgical edits.
</failure_conditions>
