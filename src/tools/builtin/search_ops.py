# Citrine v0.1.5
# src/tools/builtin/search_ops.py
# Version: 2
# Purpose: Built-in tools for search operations.
# Primary: grep, find, semantic_search, sync_semantic_index.

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated, Literal
import glob
import asyncio
from pathlib import Path
from src.tools.subprocess_utils import run_async_subprocess


@toolbox.tool(
    name="codebase_search",
    description="Search the codebase using path globs, regex patterns, or semantic meaning.",
)
async def codebase_search(
    action: Literal["path_glob", "regex_pattern", "semantic"],
    query: str,
    directory: str | None = ".",
    top_k: int | None = 5,
) -> str:
    if action == "semantic":
        return await get_executor().semantic_manager.search(query, top_k or 5)
        
    resolved = get_executor()._resolve_path(directory or ".")
    if not resolved.exists():
        return f"[ERROR] Directory not found: {directory}"
        
    try:
        if action == "path_glob":
            if "*" not in query and "?" not in query:
                query = f"*{query}*"

            def _glob_io():
                return glob.glob(str(resolved / "**" / query), recursive=True)

            matches = await asyncio.to_thread(_glob_io)
            if not matches:
                return "(no files matched)"
            rel_matches = sorted(
                str(Path(m).relative_to(get_executor().workspace_root)) for m in matches
            )
            return "\n".join(rel_matches)
            
        elif action == "regex_pattern":
            if not query:
                return "[ERROR] search pattern cannot be empty."
            import shutil
            has_rg = shutil.which("rg") is not None
            if has_rg:
                cmd = ["rg", "-n", "-C", "1", query, str(resolved)]
            else:
                cmd = ["grep", "-r", "-n", "-C", "1", "-e", query, str(resolved)]
                
            try:
                returncode, stdout, stderr = await run_async_subprocess(
                    cmd, timeout=10, is_shell=False
                )
            except asyncio.TimeoutError:
                return "[ERROR] search timed out."
                
            if returncode > 1:
                return f"[ERROR] search failed:\n{stderr}"
            return stdout or stderr or "(no matches)"
            
        else:
            return "[ERROR] Invalid action. Must be 'path_glob', 'regex_pattern', or 'semantic'."
    except OSError as e:
        return f"[ERROR] search failed: {e}"


@toolbox.tool(
    name="sync_semantic_index",
    description="Synchronize the semantic search vector index by scanning for modified files and updating embeddings. Do this if semantic_search cannot find recent changes.",
)
async def sync_semantic_index() -> str:
    try:
        return await get_executor().semantic_manager.sync_index()
    except Exception as e:
        return f"[ERROR] Failed to sync semantic index: {e}"





@toolbox.tool(
    name="load_skill",
    description="Load and read the playbook instructions for a specific skill. Unlocks any locked tools associated with that skill.",
)
async def load_skill(
    skill_name: Annotated[
        str,
        Field(
            description="The name of the skill playbook to load (e.g., 'git-ops', 'web-search')."
        ),
    ],
) -> str:
    if get_executor() is None or not hasattr(get_executor(), "install_dir"):
        return (
            "[ERROR] No valid execution get_executor() available (missing install_dir)."
        )

    def _blocking_io():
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
            return f"[ERROR] Skill '{skill_name}' not found."

        skill_file = matches[0]
        try:
            content = skill_file.read_text(encoding="utf-8")
            import re

            tools_list: list[str] = []
            match = re.search(r"allowed-tools:\s*(.+)", content)
            if match:
                tools_list = re.findall(r"[\w_-]+", match.group(1))

            # Unlock tools directly — this is the single authority for runtime tool
            # unlocking. The registry records these as unlock events, which the agent
            # loop drains and attaches to the tool's history entry as structured data;
            # session replay reads that field. The [UNLOCKED_TOOLS: ...] text marker
            # below is DISPLAY-ONLY (model awareness) — nothing parses it.
            from src.tools.tool_executor import registry as _registry
            for tool_name in tools_list:
                _registry.unlock_tool(tool_name.strip())

            unlocked_marker = (
                f"[UNLOCKED_TOOLS: {', '.join(tools_list)}]" if tools_list else "[UNLOCKED_TOOLS: none]"
            )

            return (
                f"[SYSTEM SUCCESS] Skill '{skill_name}' loaded!\n"
                f"{unlocked_marker}\n"
                f"DO NOT CALL load_skill FOR THIS SKILL AGAIN.\n\n"
                f"--- {skill_file.relative_to(get_executor().install_dir)} ---\n"
                f"{content}"
            )
        except Exception as e:
            return f"[ERROR] Could not read skill playbook: {e}"

    return await asyncio.to_thread(_blocking_io)

