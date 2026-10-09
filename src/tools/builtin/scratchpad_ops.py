# Citrine
# src/tools/builtin/scratchpad_ops.py
# Purpose: Built-in tool for agent-writable, per-iteration scratchpad
#          (distinct from plan.md and the system-owned <environment> telemetry block).
# Primary: update_scratchpad.

import asyncio
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from src.memory.paths import get_scratchpad_path
from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor

MAX_CHARS = 4000  # keep it cheap to re-inject every iteration
MAX_ENTRY_CHARS = 1000  # max chars for a single append entry


def _scratchpad_path() -> Path | None:
    """Resolve the active session's scratchpad.md from the tool executor."""
    try:
        ex = get_executor()
    except Exception:
        return None
    session_dir = ex.get_session_dir() if hasattr(ex, "get_session_dir") else None
    if session_dir is None:
        return None
    return get_scratchpad_path(session_dir=session_dir, ensure_parent=True)



@toolbox.tool(
    name="update_scratchpad",
    description=(
        "Read/write your own scratch notes DURING a multi-step task — running "
        "hypotheses, intermediate findings, what you've ruled out. Unlike `plan` "
        "(upfront structure, coarse overwrite), this is meant to be revised "
        "after every tool result and is re-shown to you on the next step. "
        "mode='append' adds a line; mode='replace' rewrites the whole note; "
        "mode='clear' wipes it; mode='read' (or omitting content) returns current notes."
    ),
)
async def update_scratchpad(
    content: Annotated[
        str,
        Field(description="Note content. Ignored for mode='clear' or mode='read'."),
    ] = "",
    mode: Annotated[
        Literal["append", "replace", "clear", "read"],
        Field(description="How to apply content: 'append', 'replace', 'clear', or 'read'."),
    ] = "append",
) -> str:
    def _blocking_io() -> str:
        path = _scratchpad_path()
        if path is None:
            return "[ERROR] No active session for scratchpad."

        if mode == "clear":
            path.write_text("", encoding="utf-8")
            return "[SYSTEM SUCCESS] Scratchpad cleared."

        existing = path.read_text(encoding="utf-8") if path.exists() else ""

        if mode == "read" or (mode == "append" and not content.strip()):
            if existing.strip():
                return f"[SYSTEM SUCCESS] Current scratchpad:\n\n--- Scratchpad ---\n{existing}"
            return "[SYSTEM SUCCESS] Scratchpad is empty."

        if mode not in ("append", "replace"):
            return f"[ERROR] Invalid mode '{mode}'. Must be 'append', 'replace', 'clear', or 'read'."

        if mode == "replace":
            new_text = content.strip()
        else:  # mode == "append"
            note = content.strip()
            if len(note) > MAX_ENTRY_CHARS:
                note = note[:MAX_ENTRY_CHARS].rstrip() + "... [truncated]"
            new_text = (existing + f"\n- {note}").strip() if existing else f"- {note}".strip()

        if len(new_text) > MAX_CHARS:
            tail = new_text[-MAX_CHARS:]
            if not tail.startswith("- "):
                cut_idx = tail.find("\n- ")
                if cut_idx != -1:
                    new_text = tail[cut_idx + 1:]
                else:
                    nl_idx = tail.find("\n")
                    if nl_idx != -1:
                        new_text = tail[nl_idx + 1:]
                    else:
                        sent_idx = tail.find(". ")
                        if sent_idx != -1 and sent_idx < 300:
                            new_text = tail[sent_idx + 2:]
                        else:
                            sp_idx = tail.find(" ")
                            if sp_idx != -1 and sp_idx < 100:
                                new_text = tail[sp_idx + 1:]
                            else:
                                new_text = tail
            else:
                new_text = tail
            return_msg = f"[SYSTEM SUCCESS] Updated (truncated to last {MAX_CHARS} chars)."
        else:
            return_msg = "[SYSTEM SUCCESS] Scratchpad updated."

        path.write_text(new_text, encoding="utf-8")
        return f"{return_msg}\n\n--- Scratchpad ---\n{new_text}"

    return await asyncio.to_thread(_blocking_io)
