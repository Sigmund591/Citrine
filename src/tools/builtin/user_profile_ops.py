# Citrine
# src/tools/builtin/user_profile_ops.py
# Purpose: Built-in tool for mutating the permanent user profile (USER.md).
# Primary: manage_user_profile.

import asyncio
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from src.core import config as citrine_config
from src.core.paths import get_memory_dir
from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor
from src.utils import llm_utils


def _read_user_profile_entries() -> tuple[Path, list[str], str]:
    file_path = get_memory_dir(get_executor().install_dir) / "USER.md"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    if not file_path.exists():
        file_path.write_text("", encoding="utf-8")
    content = file_path.read_text(encoding="utf-8").strip()
    entries = [p.strip() for p in re.split(r"\n\s*\n", content) if p.strip()]
    return file_path, entries, content


def _write_user_profile_entries(file_path: Path, entries: list[str], old_content: str) -> str:
    max_chars = int(citrine_config.get("memory.user_profile_max_chars", 4096))
    new_content = "\n\n".join(entries) if entries else ""

    if len(new_content) > max_chars:
        snippet = llm_utils.truncate_head(old_content, 500, suffix="\n...(truncated)")
        return (
            f"[ERROR] Character limit exceeded. Max is {max_chars}, but new size would be "
            f"{len(new_content)}. Current memory usage:\n\n{snippet}\n\n"
            "Please consolidate existing memories using manage_user_profile(action='replace')."
        )

    from src.core.workspace import WorkspaceManager

    mgr = WorkspaceManager(get_executor().workspace_root, get_executor().install_dir)
    mgr.backup_file(file_path)

    file_path.write_text(new_content, encoding="utf-8")
    return "[SYSTEM SUCCESS] USER memory updated (changes visible next session)."


@toolbox.tool(
    name="manage_user_profile",
    description=(
        "Mutate the permanent user profile (USER.md). action='add' appends a new fact; "
        "action='replace' swaps an entry matched by old_text with new_fact; "
        "action='remove' deletes an entry matched by old_text. replace/remove reject "
        "ambiguous substring matches."
    ),
)
async def manage_user_profile(
    action: Annotated[
        Literal["add", "replace", "remove"],
        Field(description="The mutation to perform: 'add', 'replace', or 'remove'."),
    ],
    fact: Annotated[
        str,
        Field(description="For action='add': the new fact or preference to record."),
    ] = "",
    old_text: Annotated[
        str,
        Field(
            description="For action='replace' or 'remove': substring uniquely matching the existing entry."
        ),
    ] = "",
    new_fact: Annotated[
        str,
        Field(description="For action='replace': the replacement fact or preference."),
    ] = "",
) -> str:
    if action not in ("add", "replace", "remove"):
        return f"[ERROR] Invalid action '{action}'. Must be 'add', 'replace', or 'remove'."

    if action == "add" and not fact.strip():
        return "[ERROR] Must provide 'fact' for action='add'."
    if action == "replace" and (not old_text or not new_fact):
        return "[ERROR] Must provide both 'old_text' and 'new_fact' for action='replace'."
    if action in ("replace", "remove") and not old_text:
        return f"[ERROR] Must provide 'old_text' for action='{action}'."

    def _blocking_io():
        file_path, entries, content = _read_user_profile_entries()

        if action == "add":
            entries.append(fact.strip())
        else:
            matches = [i for i, e in enumerate(entries) if old_text in e]
            if not matches:
                return f"[ERROR] Could not find any entry containing: '{old_text}'"
            if len(matches) > 1:
                return (
                    f"[ERROR] Ambiguous: {len(matches)} entries contain '{old_text}'. "
                    "Be more specific."
                )
            if action == "replace":
                entries[matches[0]] = new_fact.strip()
            else:
                entries.pop(matches[0])

        return _write_user_profile_entries(file_path, entries, content)

    return await asyncio.to_thread(_blocking_io)
