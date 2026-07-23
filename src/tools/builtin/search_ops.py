# Citrine v0.2.0
# src/tools/builtin/search_ops.py
# Purpose: Built-in tools for search operations.
# Primary: grep, find, semantic_search, sync_semantic_index.

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated
import asyncio


@toolbox.tool(
    name="semantic_search",
    description="Search the codebase using semantic meaning. Powered by Citrine's semantic index.",
)
async def semantic_search(
    query: str,
    top_k: int | None = 5,
) -> str:
    return await get_executor().semantic_manager.search(query, top_k or 5)



@toolbox.tool(
    name="sync_semantic_index",
    description="Synchronize the semantic search vector index by scanning for modified files and updating embeddings. Do this if semantic_search cannot find recent changes.",
)
async def sync_semantic_index() -> str:
    try:
        return await get_executor().semantic_manager.sync_index()
    except Exception as e:
        return f"[ERROR] Failed to sync semantic index: {e}"



def _read_skills_manifest() -> list[dict] | str:
    """Read skills from the workspace manifest (.citrine/workspace.yaml).

    Returns a list of skill dicts on success, or an error string on failure.
    """
    from src.core import workspace_manifest

    manifest = workspace_manifest.load(get_executor().workspace_root)
    skills = manifest.skills

    if not skills:
        return (
            "[INFO] No skills registered for this workspace. "
            "Add entries to the `skills:` section in `.citrine/workspace.yaml`."
        )
    return skills


@toolbox.tool(
    name="list_skills",
    description="List available skills that unlock additional tools (e.g., version control, code analysis). Call this before working on existing files to discover tools like run_bash_command.",
)
async def list_skills() -> str:
    """Read the workspace manifest and return a formatted skill index."""

    def _blocking_io():
        result = _read_skills_manifest()
        if isinstance(result, str):
            return result

        lines: list[str] = []
        for entry in result:
            name = entry.get("name", "")
            desc = entry.get("description", "")
            if name:
                lines.append(f"- **{name}**: {desc}" if desc else f"- **{name}**")

        if not lines:
            return "[INFO] Skill registry is empty."
        return "Available skills:\n\n" + "\n".join(lines)

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="load_skill",
    description="Load a skill by name to unlock its tools. Example: load_skill('code-intelligence') unlocks advanced code analysis tools.",
)
async def load_skill(
    skill_name: Annotated[
        str,
        Field(
            description="The name of the skill to load (e.g., 'code-intelligence', 'version-control')."
        ),
    ],
) -> str:
    if get_executor() is None or not hasattr(get_executor(), "install_dir"):
        return "[ERROR] Internal system error: Tool execution environment is uninitialized. Please inform the user that Citrine must be restarted."

    def _blocking_io():
        # Resolve skill via the workspace manifest
        manifest = _read_skills_manifest()
        if isinstance(manifest, str):
            return manifest

        entry = None
        for s in manifest:
            if str(s.get("name", "")).lower() == skill_name.lower():
                entry = s
                break

        if entry is None:
            known = ", ".join(str(s.get("name", "")) for s in manifest if s.get("name"))
            return (
                f"[ERROR] Skill '{skill_name}' is not registered in this workspace.\n"
                f"Registered skills: {known}"
            )

        rel_path = entry.get("path", "")
        if not rel_path:
            return f"[ERROR] Skill '{skill_name}' has no path in workspace.yaml."

        skill_file = get_executor().install_dir / "skills" / rel_path
        if not skill_file.exists():
            return (
                f"[ERROR] Skill file not found at: {rel_path}\n"
                f"Verify the path in .citrine/workspace.yaml is correct."
            )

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
                f"--- {rel_path} ---\n"
                f"{content}"
            )
        except Exception as e:
            return f"[ERROR] Could not read skill playbook: {e}"

    return await asyncio.to_thread(_blocking_io)


