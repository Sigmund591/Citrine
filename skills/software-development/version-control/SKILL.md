---
name: version-control
description: Use when you need to view git history, blame, or commit changes to the repository.
allowed-tools: run_bash_command
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux, macos, windows]
---

# Version Control Skill

## Overview

This skill provides the authorization and constraints for interacting with the local git repository.

## When to Use

Use this skill when:

- You need to track down when a bug was introduced using `run_bash_command(command="git log")` or `git blame`.
- You need to review unstaged changes before finalizing using `run_bash_command(command="git status")` and `git diff`.
- You have completed a discrete unit of work and are ready to save it using `run_bash_command(command="git commit -m '...'")`.

## Rules of Engagement

1. **Micro-Commits**: Always commit small, logical units of work. Do not bundle massive refactors into a single commit unless explicitly asked.
2. **Commit Message Format**: Follow conventional commits:
   - `feat: added new login system`
   - `fix: resolved null pointer in auth.py`
   - `chore: updated dependencies`
3. **Review Before Commit**: Always use `run_bash_command(command="git diff")` or `git status` before running a commit to ensure you are not committing unintended changes.

## Verification Checklist

- [ ] Reviewed `git status` before committing.
- [ ] Commit message uses Conventional Commits formatting.
- [ ] Commit represents a single, atomic logical change.

## Tool Documentation

To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`run_bash_command`**

- Description: Execute a git command in the workspace repository.
- Arguments: `{"command": "string"}`
- Usage: `call_tool(name="run_bash_command", arguments={"command": "git status"})`
