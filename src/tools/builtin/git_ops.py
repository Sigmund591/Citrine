# Citrine v0.0.6
# src/tools/builtin/git_ops.py
# Version: 1
# Purpose: Built-in tools for git operations.
# Primary: git_log, git_blame, git_commit, get_git_status, get_git_diff.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
from pathlib import Path

class GitLogArgs(BaseModel):
    path: str | None = Field(None, description="Optional relative path to get log for a specific file.")
    n: int = Field(default=10, description="Number of commits to show.")

@registry.register(
    name="git_log",
    description="Get the commit history for the workspace or a specific file.",
    schema=GitLogArgs,
    locked=True
)
def git_log(path: str | None = None, n: int = 10, context: Any = None) -> str:
    cmd = ["git", "log", f"-n{n}", "--oneline"]
    if path:
        try:
            resolved = context._resolve_path(path)
            cmd.append(str(resolved))
        except ValueError as e:
            return f"[ERROR] {e}"
    try:
        result = subprocess.run(cmd, cwd=str(context.workspace_root), capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return f"[ERROR] git log failed: {result.stderr}"
        return result.stdout or "No commits."
    except Exception as e:
        return f"[ERROR] git log failed: {e}"

class GitBlameArgs(BaseModel):
    path: str = Field(..., description="Workspace-relative file path to blame.")

@registry.register(
    name="git_blame",
    description="Get git blame for a file, showing who changed each line and when.",
    schema=GitBlameArgs,
    locked=True
)
def git_blame(path: str, context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
    cmd = ["git", "blame", str(resolved)]
    try:
        result = subprocess.run(cmd, cwd=str(context.workspace_root), capture_output=True, text=True, timeout=20)
        if result.returncode != 0:
            return f"[ERROR] git blame failed: {result.stderr}"
        return result.stdout or "No blame info."
    except Exception as e:
        return f"[ERROR] git blame failed: {e}"

class GitCommitArgs(BaseModel):
    message: str = Field(..., description="Commit message.")

@registry.register(
    name="git_commit",
    description="Record changes to the repository with a commit message.",
    schema=GitCommitArgs,
    locked=True
)
def git_commit(message: str, context: Any = None) -> str:
    cmd = ["git", "commit", "-m", message]
    try:
        result = subprocess.run(cmd, cwd=str(context.workspace_root), capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return f"[ERROR] git commit failed: {result.stderr}"
        return result.stdout or "Committed."
    except Exception as e:
        return f"[ERROR] git commit failed: {e}"

class NoArgs(BaseModel):
    """For tools that take no arguments (e.g., get_project_outline, get_env)."""
    pass

@registry.register(
    name="get_git_status",
    description="Get the current git status of the workspace (modified, untracked, staged files).",
    schema=NoArgs,
    locked=True
)
def get_git_status(context: Any = None) -> str:
    try:
        result = subprocess.run(["git", "status", "-s"], cwd=str(context.workspace_root), capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            return f"[ERROR] git status failed: {result.stderr}"
        return result.stdout or "Working tree clean."
    except Exception as e:
        return f"[ERROR] git status failed: {e}"

class GitDiffArgs(BaseModel):
    path: str | None = Field(None, description="Optional relative path to get diff for a specific file.")

@registry.register(
    name="get_git_diff",
    description="Get the git diff for the workspace or a specific file.",
    schema=GitDiffArgs,
    locked=True
)
def get_git_diff(path: str | None = None, context: Any = None) -> str:
    cmd = ["git", "diff"]
    if path:
        try:
            resolved = context._resolve_path(path)
            cmd.append(str(resolved))
        except ValueError as e:
            return f"[ERROR] {e}"
    try:
        result = subprocess.run(cmd, cwd=str(context.workspace_root), capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return f"[ERROR] git diff failed: {result.stderr}"
        return result.stdout or "No differences."
    except Exception as e:
        return f"[ERROR] git diff failed: {e}"
