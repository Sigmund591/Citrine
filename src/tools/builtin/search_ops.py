# Citrine v0.0.5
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
    schema=GrepArgs,
    locked=True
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
            return f"[ERROR] search failed:\n{result.stderr}"
        output = result.stdout or result.stderr or "(no matches)"
        return output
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
    schema=FindArgs,
    locked=True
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
        return "\n".join(rel_matches)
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


def _parse_frontmatter(content: str) -> tuple[dict, str]:
    stripped = content.lstrip()
    if not stripped.startswith("---"):
        return {}, content
    parts = stripped.split("---", 2)
    if len(parts) >= 3:
        try:
            import yaml
            meta = yaml.safe_load(parts[1]) or {}
            return meta, parts[2]
        except Exception:
            return {}, content
    return {}, content


class SearchSkillsArgs(BaseModel):
    query: Optional[str] = Field(default=None, description="Optional text query to filter skills by name, description, or tags.")
    category: Optional[str] = Field(default=None, description="Optional category folder to filter skills.")


@registry.register(
    name="search_skills",
    description="Search for available operational playbooks in the skills/ directory.",
    schema=SearchSkillsArgs
)
def search_skills(query: Optional[str] = None, category: Optional[str] = None, context: Any = None) -> str:
    if context is None or not hasattr(context, "workspace_root"):
        return "[ERROR] No valid execution context available."
        
    skills_dir = context.workspace_root / "skills"
    if not skills_dir.exists():
        return "[ERROR] skills directory not found in workspace."
        
    results = []
    for skill_md in skills_dir.glob("**/SKILL.md"):
        try:
            rel_path = skill_md.relative_to(skills_dir)
            content = skill_md.read_text(encoding="utf-8")
        except Exception:
            continue
            
        meta, _ = _parse_frontmatter(content)
        skill_folder_name = rel_path.parent.name
        name = str(meta.get("name") or skill_folder_name)
        description = str(meta.get("description") or "")
        
        tags = []
        if "metadata" in meta and isinstance(meta["metadata"], dict):
            citrine = meta["metadata"].get("citrine", {})
            if isinstance(citrine, dict):
                tags = citrine.get("tags", [])
        elif "citrine" in meta and isinstance(meta["citrine"], dict):
            tags = meta["citrine"].get("tags", [])
        elif "tags" in meta:
            tags = meta["tags"]
            
        category_path = str(rel_path.parent.parent) if len(rel_path.parent.parts) > 1 else ""
        if not category_path:
            category_path = str(rel_path.parent)
            
        if category and category.lower() not in str(rel_path.parent).lower():
            continue
            
        if query:
            q = query.lower()
            match = (
                q in name.lower() or
                q in description.lower() or
                q in str(rel_path.parent).lower() or
                any(q in t.lower() for t in tags)
            )
            if not match:
                continue
                
        safe_rel_path = str(rel_path.parent).replace('\\', '/')
        results.append({
            "name": name,
            "category": category_path.replace("\\", "/"),
            "description": description,
            "tags": tags,
            "path": f"skills/{safe_rel_path}/SKILL.md"
        })
        
    if not results:
        return "No matching skills found."
        
    results.sort(key=lambda x: (x["category"], x["name"]))
    
    lines = [
        "| Skill Name | Category | Description | Tags | Path |",
        "| :--- | :--- | :--- | :--- | :--- |"
    ]
    for r in results:
        tags_str = ", ".join(f"`{t}`" for t in r["tags"]) if r["tags"] else "-"
        lines.append(f"| **{r['name']}** | {r['category']} | {r['description']} | {tags_str} | `{r['path']}` |")
        
    return "\n".join(lines)
