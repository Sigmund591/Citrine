# Citrine v0.0.1
# src/tools/builtin/search_ops.py
# Version: 1
# Purpose: Built-in tools for search operations.
# Primary: grep, find, semantic_search, sync_semantic_index.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
from pathlib import Path

class GrepArgs(BaseModel):
    pattern: str = Field(..., min_length=1, description="Non-empty text pattern to search for.")
    path: str = Field(default=".", description="Workspace-relative path to search within.")

@registry.register(
    name="grep",
    description="Search file contents recursively for a text pattern.",
    schema=GrepArgs
)
def grep(pattern: str, path: str = ".", context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
    if not resolved.exists():
        return f"[ERROR] Path not found: {path}"
    try:
        import shutil
        has_rg = shutil.which("rg") is not None
        
        if has_rg:
            cmd = ["rg", "-n", "-C", "1", pattern, str(resolved)]
        else:
            cmd = ["grep", "-r", "-n", "-C", "1", "-e", pattern, str(resolved)]
            
        result = subprocess.run(
            cmd, capture_output=True, text=True, shell=False, timeout=10,
        )
        if result.returncode > 1:
            return context._cap(f"[ERROR] search failed:\n{result.stderr}")
        output = result.stdout or result.stderr or "(no matches)"
        return context._cap(output)
    except subprocess.TimeoutExpired:
        return "[ERROR] search timed out."
    except OSError as e:
        return f"[ERROR] search failed: {e}"

class FindArgs(BaseModel):
    pattern: str = Field(..., min_length=1, description="Glob pattern (e.g., '*.py').")
    directory: str = Field(default=".", description="Workspace-relative directory to search.")

@registry.register(
    name="find",
    description="Locate files matching a glob pattern.",
    schema=FindArgs
)
def find(pattern: str, directory: str = ".", context: Any = None) -> str:
    try:
        resolved = context._resolve_path(directory)
    except ValueError as e:
        return f"[ERROR] {e}"
    if not resolved.is_dir():
        return f"[ERROR] Directory not found: {directory}"
    try:
        if "*" not in pattern and "?" not in pattern:
            pattern = f"*{pattern}*"
        matches = glob.glob(str(resolved / "**" / pattern), recursive=True)
        if not matches:
            return "(no files matched)"
        rel_matches = sorted(str(Path(m).relative_to(context.workspace_root)) for m in matches)
        return context._cap("\n".join(rel_matches))
    except OSError as e:
        return f"[ERROR] find failed: {e}"

class SemanticSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, description="Natural language search query.")
    top_k: int = Field(default=5, description="Number of top results to return.")

@registry.register(
    name="semantic_search",
    description="Perform a vector-based semantic search over the codebase using embeddings.",
    schema=SemanticSearchArgs
)
def semantic_search(query: str, top_k: int = 5, context: Any = None) -> str:
    return context.semantic_manager.search(query, top_k)

class SyncSemanticIndexArgs(BaseModel):
    """Tool arguments to sync the semantic index."""
    pass

@registry.register(
    name="sync_semantic_index",
    description="Synchronize the semantic search vector index by scanning for modified files and updating embeddings. Do this if semantic_search cannot find recent changes.",
    schema=SyncSemanticIndexArgs
)
def sync_semantic_index(context: Any = None) -> str:
    try:
        return context.semantic_manager.sync_index()
    except Exception as e:
        return f"[ERROR] Failed to sync semantic index: {e}"
