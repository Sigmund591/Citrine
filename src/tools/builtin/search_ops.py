from typing import Annotated
# Citrine v0.0.9
# src/tools/builtin/search_ops.py
# Version: 1
# Purpose: Built-in tools for search operations.
# Primary: grep, find, semantic_search, sync_semantic_index.

from src.tools.tool_executor import mcp, get_executor
from pydantic import BaseModel, Field
import glob
import asyncio
from pathlib import Path
from src.tools.subprocess_utils import run_async_subprocess

class GrepArgs(BaseModel):
    pattern: str = Field(..., min_length=1, description="Non-empty text pattern to search for.")
    path: str = Field(default=".", description="Workspace-relative path to search within.")

@mcp.tool(name="grep", description="Search file contents recursively for a text pattern.")
async def grep(pattern: Annotated[str, Field(description="Glob pattern (e.g., '*.py")], path: Annotated[str, Field(description="Workspace-relative path to search within.")] = ".") -> str:
    if not pattern:
        return "[ERROR] search pattern cannot be empty."
    resolved = get_executor()._resolve_path(path)
    if not resolved.exists():
        return f"[ERROR] Path not found: {path}"
    try:
        import shutil
        has_rg = shutil.which("rg") is not None
        
        if has_rg:
            cmd = ["rg", "-n", "-C", "1", pattern, str(resolved)]
        else:
            cmd = ["grep", "-r", "-n", "-C", "1", "-e", pattern, str(resolved)]
            
        try:
            returncode, stdout, stderr = await run_async_subprocess(
                cmd,
                timeout=10,
                is_shell=False
            )
        except asyncio.TimeoutError:
            return "[ERROR] search timed out."
            
        if returncode > 1:
            return f"[ERROR] search failed:\n{stderr}"
            
        output = stdout or stderr or "(no matches)"
        return output
    except OSError as e:
        return f"[ERROR] search failed: {e}"

class FindArgs(BaseModel):
    pattern: str = Field(..., min_length=1, description="Glob pattern (e.g., '*.py').")
    directory: str = Field(default=".", description="Workspace-relative directory to search.")

@mcp.tool(name="find", description="Locate files matching a glob pattern.")
def find(pattern: Annotated[str, Field(description="Glob pattern (e.g., '*.py")], directory: Annotated[str, Field(description="Workspace-relative directory to search.")] = ".") -> str:
    resolved = get_executor()._resolve_path(directory)
    if not resolved.is_dir():
        return f"[ERROR] Directory not found: {directory}"
    try:
        if "*" not in pattern and "?" not in pattern:
            pattern = f"*{pattern}*"
        matches = glob.glob(str(resolved / "**" / pattern), recursive=True)
        if not matches:
            return "(no files matched)"
        rel_matches = sorted(str(Path(m).relative_to(get_executor().workspace_root)) for m in matches)
        return "\n".join(rel_matches)
    except OSError as e:
        return f"[ERROR] find failed: {e}"

class SemanticSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, description="Natural language search query.")
    top_k: int = Field(default=5, description="Number of top results to return.")

@mcp.tool(name="semantic_search", description="Perform a vector-based semantic search over the codebase using embeddings.")
async def semantic_search(query: Annotated[str, Field(description="Exact keyword search query for past conversational turns.")], top_k: Annotated[int, Field(description="Number of top results to return.")] = 5) -> str:
    return await get_executor().semantic_manager.search(query, top_k)

class SyncSemanticIndexArgs(BaseModel):
    """Tool arguments to sync the semantic index."""
    pass

@mcp.tool(name="sync_semantic_index", description="Synchronize the semantic search vector index by scanning for modified files and updating embeddings. Do this if semantic_search cannot find recent changes.")
async def sync_semantic_index() -> str:
    try:
        return await get_executor().semantic_manager.sync_index()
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


class ListSkillsArgs(BaseModel):
    pass

@mcp.tool(name="list_skills", description="List all available operational playbooks in the skills/ directory, grouped by category.")
def list_skills() -> str:
    if get_executor() is None or not hasattr(get_executor(), "install_dir"):
        return "[ERROR] No valid execution get_executor() available (missing install_dir)."
        
    skills_dir = get_executor().install_dir / "skills"
    if not skills_dir.exists():
        return "[ERROR] skills directory not found in Citrine installation."
        
    category_descriptions = {}
    for desc_md in skills_dir.glob("**/DESCRIPTION.md"):
        try:
            content = desc_md.read_text(encoding="utf-8")
            meta, _ = _parse_frontmatter(content)
            cat_desc = meta.get("description")
            if cat_desc:
                rel = desc_md.relative_to(skills_dir)
                cat = "/".join(rel.parts[:-1]) if len(rel.parts) > 1 else "general"
                category_descriptions[cat] = str(cat_desc).strip()
        except Exception:
            continue
            
    skills_by_category = {}
    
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
        
        category_path = str(rel_path.parent.parent) if len(rel_path.parent.parts) > 1 else "general"
        category_path = category_path.replace("\\", "/")
        
        skills_by_category.setdefault(category_path, []).append((name, description))
        
    if not skills_by_category:
        return "No skills found."
        
    index_lines = ["<available_skills>"]
    for category in sorted(skills_by_category.keys()):
        cat_desc = category_descriptions.get(category, "")
        if cat_desc:
            index_lines.append(f"  {category}: {cat_desc}")
        else:
            index_lines.append(f"  {category}:")
            
        for name, desc in sorted(skills_by_category[category], key=lambda x: x[0]):
            if desc:
                index_lines.append(f"    - {name}: {desc}")
            else:
                index_lines.append(f"    - {name}")
                
    index_lines.append("</available_skills>")
    return "\n".join(index_lines)

class LoadSkillArgs(BaseModel):
    skill_name: str = Field(..., description="The name of the skill playbook to load (e.g., 'git-ops', 'web-search').")

@mcp.tool(name="load_skill", description="Load and read the playbook instructions for a specific skill. Unlocks any locked tools associated with that skill.")
def load_skill(skill_name: Annotated[str, Field(description="The name of the skill playbook to load (e.g., 'git-ops', 'web-search")]) -> str:
    if get_executor() is None or not hasattr(get_executor(), "install_dir"):
        return "[ERROR] No valid execution get_executor() available (missing install_dir)."
        
    skills_dir = get_executor().install_dir / "skills"
    
    # Simple search for the skill directory
    matches = list(skills_dir.rglob(f"{skill_name}/SKILL.md"))
    if not matches:
        # Fallback: check if the exact string matches any SKILL.md parent dir
        for p in skills_dir.rglob("SKILL.md"):
            if p.parent.name.lower() == skill_name.lower():
                matches.append(p)
                break
                
    if not matches:
        return f"[ERROR] Skill '{skill_name}' not found. Use list_skills to see available skills."
        
    skill_file = matches[0]
    try:
        content = skill_file.read_text(encoding="utf-8")
        import re
        unlocked = "its tools"
        match = re.search(r"allowed-tools:\s*(.+)", content)
        if match:
            tools_list = re.findall(r"[\w_-]+", match.group(1))
            if tools_list:
                unlocked = f"tools: {', '.join(tools_list)}"
                
        return (
            f"[SYSTEM SUCCESS] Skill '{skill_name}' loaded! "
            f"The following tools are now UNLOCKED and ready for you to call: {unlocked}\n"
            f"DO NOT CALL load_skill FOR THIS SKILL AGAIN.\n\n"
            f"--- {skill_file.relative_to(get_executor().install_dir)} ---\n"
            f"{content}"
        )
    except Exception as e:
        return f"[ERROR] Could not read skill playbook: {e}"

class SessionSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, description="Exact keyword search query for past conversational turns.")

@mcp.tool(name="session_search", description="Exact keyword search across all past conversational turns and artifacts.")
async def session_search(query: Annotated[str, Field(description="Exact keyword search query for past conversational turns.")]) -> str:
    if get_executor() is None or not hasattr(get_executor(), "workspace_root"):
        return "[ERROR] No valid execution get_executor() available."
        
    try:
        from src.memory.database import DatabaseManager
        db = DatabaseManager(get_executor().workspace_root)
        await db.connect()
        
        if not db.conn:
            return "[ERROR] Could not connect to session database."
            
        cursor = await db.conn.execute('''
            SELECT turn_id, timestamp, snippet(turns_fts, -1, '[', ']', '...', 64) as snippet
            FROM turns_fts 
            WHERE turns_fts MATCH ? 
            ORDER BY rank 
            LIMIT 5;
        ''', (query,))
        
        results = await cursor.fetchall()
        if not results:
            return f"No results found in past sessions for '{query}'."
            
        out = [f"=== SESSION SEARCH RESULTS FOR: '{query}' ==="]
        for row in results:
            out.append(f"\n[Turn {row['turn_id']}] ({row['timestamp']})")
            out.append(f"  {row['snippet']}")
            
        return "\n".join(out)
    except Exception as e:
        return f"[ERROR] Session search failed: {e}"

