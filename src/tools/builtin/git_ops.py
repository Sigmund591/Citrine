# Citrine v0.0.9
# src/tools/builtin/git_ops.py
# Version: 1
# Purpose: Built-in tools for git operations.
# Primary: git_log, git_blame, git_commit, get_git_status, get_git_diff.

from src.tools.tool_executor import mcp, get_executor
from pydantic import BaseModel, Field
from typing import Annotated, Any
from src.tools.subprocess_utils import run_async_subprocess
from pathlib import Path

class GitLogArgs(BaseModel):
    path: str | None = Field(None, description="Optional relative path to get log for a specific file.")
    n: int = Field(default=10, description="Number of commits to show.")

@mcp.tool(name="git_log", description="Get the commit history for the workspace or a specific file.")
async def git_log(path: Annotated[str | None, Field(description="Optional relative path to get diff for a specific file.")] = None, n: Annotated[int, Field(description="Number of commits to show.")] = 10) -> str:
    cmd = ["git", "log", f"-n{n}", "--oneline"]
    if path:
        cmd.append(str(path))
    try:
        returncode, stdout, stderr = await run_async_subprocess(cmd, cwd=str(get_executor().workspace_root), timeout=10)
        if returncode != 0:
            return f"[ERROR] git log failed: {stderr}"
        return stdout or "No commits."
    except Exception as e:
        return f"[ERROR] git log failed: {e}"

class GitBlameArgs(BaseModel):
    path: str = Field(..., description="Workspace-relative file path to blame.")

@mcp.tool(name="git_blame", description="Get git blame for a file, showing who changed each line and when.")
async def git_blame(path: Annotated[str, Field(description="Optional relative path to get diff for a specific file.")]) -> str:
    resolved = get_executor()._resolve_path(path)
    cmd = ["git", "blame", str(resolved)]
    try:
        returncode, stdout, stderr = await run_async_subprocess(cmd, cwd=str(get_executor().workspace_root), timeout=20)
        if returncode != 0:
            return f"[ERROR] git blame failed: {stderr}"
        return stdout or "No blame info."
    except Exception as e:
        return f"[ERROR] git blame failed: {e}"

class GitCommitArgs(BaseModel):
    message: str = Field(..., description="Commit message.")

@mcp.tool(name="git_commit", description="Record changes to the repository with a commit message.")
async def git_commit(message: Annotated[str, Field(description="Commit message.")]) -> str:
    cmd = ["git", "commit", "-m", message]
    try:
        returncode, stdout, stderr = await run_async_subprocess(cmd, cwd=str(get_executor().workspace_root), timeout=10)
        if returncode != 0:
            return f"[ERROR] git commit failed: {stderr}"
        return stdout or "Committed."
    except Exception as e:
        return f"[ERROR] git commit failed: {e}"

class NoArgs(BaseModel):
    """For tools that take no arguments (e.g., get_project_outline, get_env)."""
    pass

@mcp.tool(name="get_git_status", description="Get the current git status of the workspace (modified, untracked, staged files).")
async def get_git_status() -> str:
    try:
        returncode, stdout, stderr = await run_async_subprocess(["git", "status", "-s"], cwd=str(get_executor().workspace_root), timeout=5)
        if returncode != 0:
            return f"[ERROR] git status failed: {stderr}"
        return stdout or "Working tree clean."
    except Exception as e:
        return f"[ERROR] git status failed: {e}"

class GitDiffArgs(BaseModel):
    path: str | None = Field(None, description="Optional relative path to get diff for a specific file.")

@mcp.tool(name="get_git_diff", description="Get the git diff for the workspace or a specific file.")
async def get_git_diff(path: Annotated[str | None, Field(description="Optional relative path to get diff for a specific file.")] = None) -> str:
    cmd = ["git", "diff"]
    if path:
        cmd.append(str(path))
    try:
        returncode, stdout, stderr = await run_async_subprocess(cmd, cwd=str(get_executor().workspace_root), timeout=10)
        if returncode != 0:
            return f"[ERROR] git diff failed: {stderr}"
        return stdout or "No differences."
    except Exception as e:
        return f"[ERROR] git diff failed: {e}"
