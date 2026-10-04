# Citrine
# src/tools/builtin/memory_ops.py
# Purpose: Tools for interacting with Citrine's persistent memory and past sessions.

import asyncio
import json
import re
from pathlib import Path
from typing import Annotated

from pydantic import Field

from src.core import config as citrine_config
from src.core.paths import get_memory_dir, get_sessions_dir
from src.memory.session_store import migrate_persisted_events
from src.tools.tool_executor import get_executor, toolbox
from src.utils import llm_utils


def _turn_sort_key(d: Path) -> tuple[float, list[int | str]]:
    """Sort key for turn directories to maintain strict chronological order."""
    try:
        mtime = d.stat().st_mtime
    except OSError:
        mtime = 0.0
    parts = [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", d.name)]
    return (mtime, parts)


def _get_session_summary(session_dir: Path) -> tuple[int, str]:
    """Returns (turn_count, first_prompt_title) for a given session directory."""
    turns_dir = session_dir / "turns"
    if not turns_dir.exists():
        return 0, "No turns recorded"

    turn_subdirs = sorted(
        [sub for sub in turns_dir.iterdir() if sub.is_dir()], key=_turn_sort_key
    )
    turn_count = len(turn_subdirs)
    if turn_count == 0:
        return 0, "No turns recorded"

    first_title = ""
    first_turn_dir = turn_subdirs[0]
    first_turn_md = first_turn_dir / "turn.md"
    if first_turn_md.exists():
        try:
            content = first_turn_md.read_text(encoding="utf-8")
            import re
            m = re.search(r"\*\*User Goal:\*\*\s*(.+)", content)
            if m:
                first_title = m.group(1).strip()
            else:
                m_user = re.search(r"###\s*\[TURN\s*01\][^\n]*User\n([^\n]+)", content)
                if m_user:
                    first_title = m_user.group(1).strip()
        except Exception:
            pass

    if not first_title:
        telemetry_files = sorted(list(first_turn_dir.glob("*_telemetry.jsonl")))
        if telemetry_files:
            try:
                for line in telemetry_files[0].read_text(encoding="utf-8").splitlines():
                    data = json.loads(line)
                    if data.get("event") == "TURN_START":
                        first_title = data.get("data", {}).get("user_goal", "").strip()
                        if first_title:
                            break
            except Exception:
                pass

    if not first_title:
        chat_json = first_turn_dir / "chat_history.json"
        if chat_json.exists():
            try:
                data = json.loads(chat_json.read_text(encoding="utf-8"))
                events = migrate_persisted_events(data)
                for ev in events:
                    if ev.kind == "user" and ev.content:
                        first_title = ev.content.strip()
                        break
            except Exception:
                pass

    if not first_title:
        first_title = "Untitled Session"

    if len(first_title) > 80:
        first_title = first_title[:77] + "..."

    return turn_count, first_title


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

            recent_sessions = session_dirs[-limit:]
            output_parts = [f"--- Past Sessions (Most Recent {len(recent_sessions)}) ---\n"]
            for d in reversed(recent_sessions):
                turn_cnt, prompt_title = _get_session_summary(d)
                turn_label = f"{turn_cnt} turn" if turn_cnt == 1 else f"{turn_cnt} turns"
                output_parts.append(f"- {d.name} ({turn_label}): \"{prompt_title}\"\n")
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

            nonlocal offset
            if session_id:
                target_session = sessions_dir / session_id
                if not target_session.exists() or not target_session.is_dir():
                    # Fallback: check if session_id is a turn_id or prefix
                    matched_session = None
                    for s_dir in session_dirs:
                        turns_folder = s_dir / "turns"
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

                offset = max(offset, 1)

                if past_sessions_count < offset:
                    return (
                        f"[SYSTEM NOTICE] Cannot go back {offset} sessions. Only "
                        f"{past_sessions_count} past session(s) available."
                    )

                target_session = session_dirs[-offset]
                output_parts = [
                    f"--- Previous Session: {target_session.name} (Offset: {offset}) ---\n\n"
                ]

            # Look for plan
            plan_file = target_session / "plan.md"
            if plan_file.exists():
                output_parts.append(
                    f"--- Plan ---\n{plan_file.read_text(encoding='utf-8')}\n\n"
                )

            # Read actual turn history from turns/ directory
            turns_dir = target_session / "turns"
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
                                    data = json.loads(json_history.read_text(encoding="utf-8"))
                                    events = migrate_persisted_events(data)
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


def _sanitize_fts5_query(query: str) -> str:
    """Sanitize arbitrary search queries for safe SQLite FTS5 MATCH evaluation.

    Extracts terms or quoted phrases and wraps them as escaped FTS5 string literals
    to prevent syntax errors or column lookup failures caused by colons, brackets,
    boolean keywords (AND, OR, NOT), or unmatched quotes.
    """
    if not query:
        return ""

    # Strip null bytes and ASCII control characters that break SQLite FTS5
    query = re.sub(r"[\x00-\x1f\x7f]", " ", query)

    tokens = re.findall(r'"[^"]*"|\S+', query)
    safe_tokens: list[str] = []
    for tok in tokens:
        if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            clean = tok[1:-1].replace('"', '""')
        else:
            clean = tok.replace('"', '""')
        clean = clean.strip()
        if clean:
            safe_tokens.append(f'"{clean}"')

    return " ".join(safe_tokens)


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

        safe_query = _sanitize_fts5_query(query)
        if not safe_query:
            return f"No results found in past sessions for '{query}'."

        import sqlite3

        from src.memory.database import DatabaseManager

        db = DatabaseManager(get_executor().workspace_root)
        search_limit = int(citrine_config.get("memory.session_search_limit", 5))
        try:
            async with db.session() as conn:
                count_cursor = await conn.execute("SELECT 1 FROM turns_fts LIMIT 1;")
                has_rows = await count_cursor.fetchone()
                if not has_rows:
                    return (
                        "[SYSTEM NOTICE] Search index not yet built. Use the app for a few sessions first."
                    )

                cursor = await conn.execute(
                    """
                    SELECT session_id, turn_id, timestamp,
                           snippet(turns_fts, -1, '[', ']', '...', 64) as snippet
                    FROM turns_fts
                    WHERE turns_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?;
                """,
                    (safe_query, search_limit),
                )

                results = await cursor.fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e).lower():
                return (
                    "[SYSTEM NOTICE] Search index not yet built. Use the app for a few sessions first."
                )
            return f"[ERROR] Search failed: {e}"
        if not results:
            return f"No results found in past sessions for '{query}'."

        out = [f"=== SESSION SEARCH RESULTS FOR: '{query}' ==="]
        for row in results:
            sess_id = (
                row["session_id"]
                if "session_id" in row.keys() and row["session_id"]
                else None
            )
            header = (
                f"Session {sess_id} | Turn {row['turn_id']}"
                if sess_id
                else f"Turn {row['turn_id']}"
            )
            out.append(f"\n[{header}] ({row['timestamp']})")
            out.append(f"  {row['snippet']}")

        return "\n".join(out)
    except Exception as e:
        return f"[ERROR] Search failed: {e}"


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
            "Please consolidate existing memories using replace_user_profile_fact."
        )

    from src.core.workspace import WorkspaceManager

    mgr = WorkspaceManager(get_executor().workspace_root, get_executor().install_dir)
    mgr.backup_file(file_path)

    file_path.write_text(new_content, encoding="utf-8")
    return "[SYSTEM SUCCESS] USER memory updated (changes visible next session)."


@toolbox.tool(
    name="add_user_profile_fact",
    description="Add a new objective fact or preference to the permanent user profile (USER.md).",
)
async def add_user_profile_fact(
    fact: Annotated[str, Field(description="The new objective fact or preference to record.")],
) -> str:
    if not fact:
        return "[ERROR] Must provide 'fact' to add."

    def _blocking_io():
        file_path, entries, content = _read_user_profile_entries()
        entries.append(fact.strip())
        return _write_user_profile_entries(file_path, entries, content)

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="replace_user_profile_fact",
    description="Replace an existing fact or preference in the permanent user profile (USER.md).",
)
async def replace_user_profile_fact(
    old_text: Annotated[
        str,
        Field(description="Substring uniquely matching the existing entry to replace."),
    ],
    new_fact: Annotated[
        str,
        Field(description="The replacement fact or preference."),
    ],
) -> str:
    if not old_text:
        return "[ERROR] Must provide 'old_text' for replace."
    if not new_fact:
        return "[ERROR] Must provide 'new_fact' for replace."

    def _blocking_io():
        file_path, entries, content = _read_user_profile_entries()
        matches = [i for i, e in enumerate(entries) if old_text in e]
        if not matches:
            return f"[ERROR] Could not find any entry containing: '{old_text}'"
        if len(matches) > 1:
            return (
                f"[ERROR] Ambiguous: {len(matches)} entries contain '{old_text}'. "
                "Be more specific."
            )

        entries[matches[0]] = new_fact.strip()
        return _write_user_profile_entries(file_path, entries, content)

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="remove_user_profile_fact",
    description="Remove an existing fact or preference from the permanent user profile (USER.md).",
)
async def remove_user_profile_fact(
    old_text: Annotated[
        str,
        Field(description="Substring uniquely matching the existing entry to remove."),
    ],
) -> str:
    if not old_text:
        return "[ERROR] Must provide 'old_text' for remove."

    def _blocking_io():
        file_path, entries, content = _read_user_profile_entries()
        matches = [i for i, e in enumerate(entries) if old_text in e]
        if not matches:
            return f"[ERROR] Could not find any entry containing: '{old_text}'"
        if len(matches) > 1:
            return (
                f"[ERROR] Ambiguous: {len(matches)} entries contain '{old_text}'. "
                "Be more specific."
            )

        entries.pop(matches[0])
        return _write_user_profile_entries(file_path, entries, content)

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="plan",
    description=(
        "Structure your approach BEFORE acting on multi-step tasks (3+ edits, or "
        "research-then-act). Writes to plan.md which persists across turns. Use instead of "
        "narrating plans in prose (prose plans get truncated)."
    ),
)
async def plan(
    content: Annotated[
        str,
        Field(description="The full markdown content to write into the plan."),
    ],
) -> str:
    def _blocking_io():
        try:
            if not hasattr(get_executor(), "workspace_root"):
                return "[ERROR] Tool execution environment is missing workspace_root."

            session_dir = get_executor().get_session_dir()
            if session_dir is None:
                return "[ERROR] Tool execution environment is missing session_id."

            plan_path = session_dir / "plan.md"
            plan_path.parent.mkdir(parents=True, exist_ok=True)

            plan_path.write_text(content, encoding="utf-8")
            return "[SYSTEM SUCCESS] Successfully updated plan."
        except Exception as e:
            return f"[ERROR] Could not update plan: {e}"

    return await asyncio.to_thread(_blocking_io)
