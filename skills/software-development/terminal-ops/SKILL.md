---
name: terminal-ops
description: Use when you need to execute arbitrary Python code, run bash commands, or inspect active workspaces.
allowed-tools: run_python_snippet run_bash_command get_env list_workspaces
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
---

# Terminal Operations Skill

## Overview

This skill provides the authorization and constraints for executing arbitrary Python snippets, running bash commands, inspecting environment variables, and listing active workspace roots. 

## When to Use

Use this skill when you need to:
- Run test suites (e.g., `pytest`).
- Execute build scripts (e.g., `npm run build`, `make`).
- Run custom Python scripts to quickly debug logic or analyze data.
- List other registered workspace roots (`list_workspaces`).

## Rules of Engagement

1. **Workspace Confinement**: All commands are executed within the root directory of the workspace. Do not attempt to cd or access directories outside of the project root.
2. **Timeout Boundaries**: `run_python_snippet` has a 10s timeout. `run_bash_command` has a 30s timeout. Do not run long-standing server processes (like `npm start` or `uvicorn`) without backgrounding them.
3. **No Interactive Prompts**: Commands must be fully automated. Do not run commands that pause for user input (e.g., `apt install` without `-y`).

## Verification Checklist

- [ ] Command does not require user input (e.g., uses `-y` flags).
- [ ] Execution time is expected to be under 30 seconds.
- [ ] Scripts are safe and contain no destructive operations.
