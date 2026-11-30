# Citrine
# src/tools/builtin/session_ops.py
# Purpose: Built-in tools for recalling past sessions.
# Primary: list_past_sessions, read_past_session, search_past_sessions.

import asyncio
import re
from pathlib import Path
from typing import Annotated

from pydantic import Field

from src.core import config as citrine_config
from src.core.paths import get_sessions_dir, get_turns_dir
from src.memory.database import DatabaseManager, sanitize_fts5_query
from src.memory.session_store import (
    list_disk_sessions,
    load_persisted_session,
    resolve_safe_session_dir,
)
from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor
from src.utils import llm_utils

# Backward-compatibility alias for test callers
_sanitize_fts5_query = sanitize_fts5_query


def _turn_sort_key(d: Path) -> tuple[float, list[int | str]]:
    """Sort key for turn directories to maintain strict chronological order."""
    try:
        mtime = d.stat().st_mtime
    except OSError:
        mtime = 0.0
    parts = [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", d.name)]
    return (mtime, parts)


@toolbox.tool(
    name="list_past_sessions",
    description=(
        "List past session IDs, turn counts, and prompt titles. Blind to current active session."
    ),
)
async def list_past_sessions(
    limit: Annotated[
        int,
        Field(description="Max number of past sessions to return (default: 10)."),
    ] = 10,
) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] Tool execution environment is missing workspace_root."

        def _blocking_io():
            root = get_executor().workspace_root
            disk_sessions = list_disk_sessions(root)
            current_session_id = getattr(get_executor(), "session_id", None)
            if current_session_id:
                disk_sessions = [s for s in disk_sessions if s.id != current_session_id]

            if not disk_sessions:
                return "[SYSTEM NOTICE] No previous sessions found."

            recent_sessions = disk_sessions[:limit]
            output_parts = [f"--- Past Sessions (Most Recent {len(recent_sessions)}) ---\n"]
            for s in recent_sessions:
                turn_cnt = s.turn_count
                turn_label = f"{turn_cnt} turn" if turn_cnt == 1 else f"{turn_cnt} turns"
                title = "No turns recorded" if turn_cnt == 0 and s.title == s.id else s.title
                output_parts.append(f"- {s.id} ({turn_label}): \"{title}\"\n")
            return "".join(output_parts)

        return await asyncio.to_thread(_blocking_io)
    except Exception as e:
        return f"[ERROR] Could not list sessions: {e}"



@toolbox.tool(
    name="read_past_session",
    description="Read conversational history, plan, and artifact metadata for a past session.",
)
async def read_past_session(
    offset: Annotated[
        int,
        Field(
            description=(
                "How many sessions to go back (1 = most recent). "
                "Ignored if session_id is provided."
            )
        ),
    ] = 1,
    session_id: Annotated[
        str,
        Field(description="Specific session ID to recall."),
    ] = "",
) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] Tool execution environment is missing workspace_root."

        def _blocking_io():
            sessions_dir = get_sessions_dir(get_executor().workspace_root)
            if not sessions_dir.exists():
                return "[SYSTEM NOTICE] No previous sessions found."

            session_dirs = sorted(
                [d for d in sessions_dir.iterdir() if d.is_dir()], key=lambda x: x.name
            )
            current_session_id = getattr(get_executor(), "session_id", None)
            if current_session_id:
                session_dirs = [d for d in session_dirs if d.name != current_session_id]

            if not session_dirs:
                return "[SYSTEM NOTICE] No previous sessions found."

            if session_id:
                if current_session_id and session_id == current_session_id:
                    return f"[ERROR] Session '{session_id}' is the current active session."
                try:
                    target_session = resolve_safe_session_dir(
                        get_executor().workspace_root, session_id
                    )
                except ValueError:
                    return f"[ERROR] Invalid session or turn ID format: '{session_id}'."

                if not target_session.exists() or not target_session.is_dir():
                    # Fallback: check if session_id is a turn_id or prefix
                    matched_session = None
                    for s_dir in session_dirs:
                        turns_folder = get_turns_dir(s_dir)
                        if turns_folder.exists():
                            matching_turns = [
                                t for t in turns_folder.iterdir()
                                if t.is_dir() and session_id in t.name
                            ]
                            if matching_turns:
                                matched_session = s_dir
                                break
                    if matched_session is not None:
                        target_session = matched_session
                        output_parts = [
                            f"--- Previous Session: {target_session.name} (Resolved from Turn: {session_id}) ---\n\n"
                        ]
                    else:
                        return f"[ERROR] Session or Turn '{session_id}' not found."
                else:
                    output_parts = [f"--- Previous Session: {target_session.name} ---\n\n"]
            else:
                past_sessions_count = len(session_dirs)
                if past_sessions_count < 1:
                    return "[SYSTEM NOTICE] No previous sessions found."

                resolved_offset = max(offset, 1)

                if past_sessions_count < resolved_offset:
                    return (
                        f"[SYSTEM NOTICE] Cannot go back {resolved_offset} sessions. Only "
                        f"{past_sessions_count} past session(s) available."
                    )

                target_session = session_dirs[-resolved_offset]
                output_parts = [
                    f"--- Previous Session: {target_session.name} (Offset: {resolved_offset}) ---\n\n"
                ]

            # Look for plan
            plan_file = target_session / "plan.md"
            if plan_file.exists():
                output_parts.append(
                    f"--- Plan ---\n{plan_file.read_text(encoding='utf-8')}\n\n"
                )

            # Read actual turn history from turns/ directory
            turns_dir = get_turns_dir(target_session)
            if turns_dir.exists():
                turn_subdirs = sorted(
                    [d for d in turns_dir.iterdir() if d.is_dir()], key=_turn_sort_key
                )
                if turn_subdirs:
                    output_parts.append("--- Session Conversational History ---\n")
                    for idx, turn_sub in enumerate(turn_subdirs, start=1):
                        turn_md = turn_sub / "turn.md"
                        if turn_md.exists():
                            try:
                                turn_text = turn_md.read_text(encoding="utf-8").strip()
                                output_parts.append(f"\n--- [Turn {idx}] ---\n{turn_text}\n")
                            except Exception:
                                pass
                        else:
                            # Fallback: read chat_history.json if turn.md is missing
                            json_history = turn_sub / "chat_history.json"
                            if json_history.exists():
                                try:
                                    persisted = load_persisted_session(json_history)
                                    events = persisted.events if persisted else []
                                    turn_lines = [f"\n--- [Turn {idx}] ---"]
                                    turn_lines.extend(
                                        f"[{ev.kind.capitalize()}]: {text}"
                                        for ev, text in (
                                            (ev, ev.to_turn_event().display_text) for ev in events
                                        )
                                        if ev.kind and text
                                    )
                                    output_parts.append("\n".join(turn_lines) + "\n")
                                except Exception:
                                    pass

            # Also check output artifacts
            if turns_dir.exists():
                artifacts = sorted([f for f in turns_dir.rglob("Artifacts/*") if f.is_file()])
                if artifacts:
                    output_parts.append("\n--- Session Output Artifacts ---\n")
                    for art in artifacts:
                        rel_art = art.relative_to(target_session)
                        output_parts.append(
                            f"- Artifact [{art.name}]: {len(art.read_bytes())} bytes ({rel_art})\n"
                        )

            # Budget truncation
            output = "".join(output_parts)
            budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))
            if len(output) > budget_chars:
                output = llm_utils.truncate_head(
                    output,
                    budget_chars - 200,
                    suffix="\n\n... [TRUNCATED: Past session history truncated to fit budget] ...",
                )

            return output

        return await asyncio.to_thread(_blocking_io)
    except Exception as e:
        return f"[ERROR] Could not read session: {e}"


@toolbox.tool(
    name="search_past_sessions",
    description="Keyword search across past conversation turns using SQLite FTS5 index.",
)
async def search_past_sessions(
    query: Annotated[
        str,
        Field(
            description="Keyword to search across past conversational turns."
        ),
    ],
) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] Tool execution environment is missing workspace_root."

        if not query or not query.strip():
            return "[ERROR] Must provide 'query' for search action."

        db = DatabaseManager(get_executor().workspace_root)
        search_limit = int(citrine_config.get("memory.session_search_limit", 5))

        search_result = await db.search_turns(query, limit=search_limit)
        if not search_result.index_built:
            return (
                "[SYSTEM NOTICE] Search index not yet built. Use the app for a few sessions first."
            )

        if not search_result.results:
            return f"No results found in past sessions for '{query}'."

        out = [f"=== SESSION SEARCH RESULTS FOR: '{query}' ==="]
        for item in search_result.results:
            header = (
                f"Session {item.session_id} | Turn {item.turn_id}"
                if item.session_id and item.session_id not in ("None", "Unknown")
                else f"Turn {item.turn_id}"
            )
            out.append(f"\n[{header}] ({item.timestamp})")
            out.append(f"  {item.snippet}")

        return "\n".join(out)
    except Exception as e:
        return f"[ERROR] Search failed: {e}"
