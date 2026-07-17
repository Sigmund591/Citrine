---
name: version-control
description: Use when you need to view git history, blame, or commit changes to the repository.
allowed-tools: git_op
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
- You need to track down when a bug was introduced using `git_op(action="log")` or `git_op(action="blame")`.
- You need to review unstaged changes before finalizing using `git_op(action="status")` and `git_op(action="diff")`.
- You have completed a discrete unit of work and are ready to save it using `git_op(action="commit")`.

## Rules of Engagement

1. **Micro-Commits**: Always commit small, logical units of work. Do not bundle massive refactors into a single commit unless explicitly asked.
2. **Commit Message Format**: Follow conventional commits:
   - `feat: added new login system`
   - `fix: resolved null pointer in auth.py`
   - `chore: updated dependencies`
3. **Review Before Commit**: Always use `git_op(action="diff")` or `git_op(action="status")` before running a commit to ensure you are not committing unintended changes.

## Verification Checklist

- [ ] Reviewed `git_op(action="status")` before committing.
- [ ] Commit message uses Conventional Commits formatting.
- [ ] Commit represents a single, atomic logical change.
