# Citrine v0.3.0
# src/tools/builtin/working_memory_ops.py
# Purpose: Agent-writable, per-iteration working memory (distinct from plan.md
#          and the kernel-owned <environment> telemetry block).
# Owns: working_memory.md read/write for the active session.
# Does NOT own: plan.md (memory_ops.py), environment telemetry (turn_bootstrap.py).

import asyncio
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from src.tools.tool_executor import toolbox
from src.tools.workspace_context import get_executor

MAX_CHARS = 4000  # keep it cheap to re-inject every iteration
MAX_ENTRY_CHARS = 1000  # max chars for a single append entry


def _wm_path() -> Path | None:
    """Resolve the active session's working_memory.md from the tool executor."""
    try:
        ex = get_executor()
    except Exception:
        return None
    session_dir = ex.get_session_dir() if hasattr(ex, "get_session_dir") else None
    if session_dir is None:
        return None
    p = session_dir / "working_memory.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


@toolbox.tool(
    name="update_working_memory",
    description=(
        "Read/write your own scratch notes DURING a multi-step task — running "
        "hypotheses, intermediate findings, what you've ruled out. Unlike `plan` "
        "(upfront structure, coarse overwrite), this is meant to be revised "
        "after every tool result and is re-shown to you on the next step. "
        "mode='append' adds a line; mode='replace' rewrites the whole note; "
        "mode='clear' wipes it; mode='read' (or omitting content) returns current notes."
    ),
)
async def update_working_memory(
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
        path = _wm_path()
        if path is None:
            return "[ERROR] No active session for working memory."

        if mode == "clear":
            path.write_text("", encoding="utf-8")
            return "[SYSTEM SUCCESS] Working memory cleared."

        existing = path.read_text(encoding="utf-8") if path.exists() else ""

        if mode == "read" or (mode == "append" and not content.strip()):
            if existing.strip():
                return f"[SYSTEM SUCCESS] Current working memory:\n\n--- Working Memory ---\n{existing}"
            return "[SYSTEM SUCCESS] Working memory is empty."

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
            return_msg = "[SYSTEM SUCCESS] Working memory updated."

        path.write_text(new_text, encoding="utf-8")
        return f"{return_msg}\n\n--- Working Memory ---\n{new_text}"

    return await asyncio.to_thread(_blocking_io)
