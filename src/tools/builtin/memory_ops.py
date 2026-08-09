# Citrine v0.2.0
# src/tools/builtin/memory_ops.py
# Purpose: Tools for interacting with Citrine's persistent memory and past sessions.

from typing import Annotated
from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from src.core import config as citrine_config
import json
import asyncio
from src.utils import llm_utils


@toolbox.tool(
    name="query_past_sessions",
    description="Manage and recall past sessions. Actions: 'list' (see past session IDs), 'read' (read specific session by offset/id), or 'search' (keyword search across past turns).",
)
async def query_past_sessions(
    action: Annotated[
        str,
        Field(
            description="The action to perform: 'list', 'read', or 'search'."
        ),
    ] = "read",
    offset: Annotated[
        int,
        Field(
            description="How many sessions to go back (1 = most recent). Used for 'read'."
        ),
    ] = 1,
    session_id: Annotated[
        str,
        Field(
            description="Specific session ID to recall for 'read'."
        ),
    ] = "",
    limit: Annotated[
        int,
        Field(
            description="Number of sessions to return for the 'list' action."
        ),
    ] = 10,
    query: Annotated[
        str,
        Field(
            description="Keyword to search across past conversational turns. Used for 'search'."
        ),
    ] = "",
) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] Tool execution environment is missing workspace_root."

        if action == "search":
            if not query:
                return "[ERROR] Must provide 'query' for search action."
            from src.memory.database import DatabaseManager
            import sqlite3

            db = DatabaseManager(get_executor().workspace_root)
            search_limit = int(citrine_config.get("memory.session_search_limit", 5))
            try:
                async with db.session() as conn:
                    cursor = await conn.execute(
                        """
                        SELECT turn_id, timestamp, snippet(turns_fts, -1, '[', ']', '...', 64) as snippet
                        FROM turns_fts 
                        WHERE turns_fts MATCH ? 
                        ORDER BY rank 
                        LIMIT ?;
                    """,
                        (query, search_limit),
                    )

                    results = await cursor.fetchall()
            except sqlite3.OperationalError:
                return "[SYSTEM NOTICE] Search index not yet built. Use the app for a few sessions first."
            if not results:
                return f"No results found in past sessions for '{query}'."

            out = [f"=== SESSION SEARCH RESULTS FOR: '{query}' ==="]
            for row in results:
                out.append(f"\n[Turn {row['turn_id']}] ({row['timestamp']})")
                out.append(f"  {row['snippet']}")

            return "\n".join(out)

        def _blocking_io():
            sessions_dir = get_executor().workspace_root / ".citrine" / "sessions"
            if not sessions_dir.exists():
                return "[SYSTEM NOTICE] No previous sessions found."

            session_dirs = sorted([d for d in sessions_dir.iterdir() if d.is_dir()], key=lambda x: x.name)

            # Filter out the current active session to make it blind to this tool
            current_session_id = getattr(get_executor(), "session_id", None)
            if current_session_id:
                session_dirs = [d for d in session_dirs if d.name != current_session_id]

            if not session_dirs:
                return "[SYSTEM NOTICE] No previous sessions found."

            if action == "list":
                # List the most recent 'limit' sessions
                recent_sessions = session_dirs[-limit:]
                output = f"--- Past Sessions (Most Recent {len(recent_sessions)}) ---\n"
                # Show the most recent at the top
                for d in reversed(recent_sessions):
                    output += f"- {d.name}\n"
                return output

            elif action == "read":
                nonlocal offset
                if session_id:
                    target_session = sessions_dir / session_id
                    if not target_session.exists() or not target_session.is_dir():
                        return f"[ERROR] Session '{session_id}' not found."
                    output = f"--- Previous Session: {target_session.name} ---\n\n"
                else:
                    past_sessions_count = len(session_dirs)

                    if past_sessions_count < 1:
                        return "[SYSTEM NOTICE] No previous sessions found."

                    if offset < 1:
                        offset = 1

                    if past_sessions_count < offset:
                        return f"[SYSTEM NOTICE] Cannot go back {offset} sessions. Only {past_sessions_count} past session(s) available."

                    target_session = session_dirs[-offset]
                    output = f"--- Previous Session: {target_session.name} (Offset: {offset}) ---\n\n"

                # Look for plan
                plan_file = target_session / "plan.md"
                if plan_file.exists():
                    output += (
                        f"--- Plan ---\n{plan_file.read_text(encoding='utf-8')}\n\n"
                    )

                # Read the telemetry/turns to get the final goal
                turns_dir = target_session / "turns"
                if turns_dir.exists():
                    turns = sorted(list(turns_dir.rglob("*_telemetry.jsonl")))
                    if turns:
                        goals = []
                        for turn_file in turns:
                            try:
                                lines = turn_file.read_text(encoding="utf-8").splitlines()
                                for line in lines:
                                    data = json.loads(line)
                                    if data.get("event") == "TURN_START":
                                        goal = data.get("data", {}).get("user_goal")
                                        if goal:
                                            goals.append(goal)
                            except Exception:
                                pass

                        if goals:
                            output += "--- User Goals From Session ---\n"
                            for i, goal in enumerate(goals):
                                output += f"{i + 1}. {goal}\n"
                            output += "\n"

                # Also check output artifacts
                artifacts = []
                if turns_dir.exists():
                    artifacts = sorted([f for f in turns_dir.rglob("Artifacts/*") if f.is_file()])
                    if artifacts:
                        output += "--- Generated Outputs/Chat Logs ---\n"
                        for art in artifacts:
                            if art.name.startswith("chat_"):
                                try:
                                    chat_lines = art.read_text(encoding="utf-8").splitlines()
                                    last_msg = (
                                        "\n".join(chat_lines[-5:])
                                        if len(chat_lines) > 5
                                        else "\n".join(chat_lines)
                                    )
                                    output += (
                                        f"Artifact [{art.name}] ending with:\n{last_msg}\n\n"
                                    )
                                except Exception:
                                    pass
                            else:
                                output += (
                                    f"Artifact [{art.name}]: {len(art.read_bytes())} bytes\n"
                                )

                return output
            else:
                return f"[ERROR] Invalid action '{action}'. Use 'list', 'read', or 'search'."

        return await asyncio.to_thread(_blocking_io)
    except Exception as e:
        return f"[ERROR] Could not manage session: {e}"


@toolbox.tool(
    name="update_user_profile",
    description="Update the user's permanent profile. Record objective facts and preferences only. Do not use as an event log or include appraisals.",
)
async def update_user_profile(
    action: Annotated[
        str, Field(description="Action to perform: 'add', 'replace', or 'remove'.")
    ],
    fact: Annotated[str, Field(description="The new fact to add or replace.")] = "",
    old_text: Annotated[
        str,
        Field(
            description="Substring matching the old entry (required for replace/remove)."
        ),
    ] = "",
) -> str:
    def _blocking_io():
        file_path = get_executor().install_dir / ".citrine" / "memory" / "USER.md"
        max_chars = int(citrine_config.get("memory.user_profile_max_chars", 4096))

        file_path.parent.mkdir(parents=True, exist_ok=True)
        if not file_path.exists():
            file_path.write_text("", encoding="utf-8")

        content = file_path.read_text(encoding="utf-8").strip()

        entries = [e.strip() for e in content.split("\n") if e.strip()]

        if action == "add":
            if not fact:
                return "[ERROR] Must provide 'fact' to add."
            entries.append(fact.strip())
        elif action in ("replace", "remove"):
            if not old_text:
                return "[ERROR] Must provide 'old_text' for replace/remove."

            matches = [i for i, e in enumerate(entries) if old_text in e]
            if not matches:
                return f"[ERROR] Could not find any entry containing: '{old_text}'"
            if len(matches) > 1:
                return f"[ERROR] Ambiguous: {len(matches)} entries contain '{old_text}'. Be more specific."

            match_idx = matches[0]
            if action == "replace":
                if not fact:
                    return "[ERROR] Must provide 'fact' for replacement."
                entries[match_idx] = fact.strip()
            else:  # remove
                entries.pop(match_idx)
        else:
            return "[ERROR] Invalid action. Must be 'add', 'replace', or 'remove'."

        new_content = "\n\n".join(entries) if entries else ""

        if len(new_content) > max_chars:
            snippet = llm_utils.truncate_head(content, 500, suffix="\n...(truncated)")
            return (
                f"[ERROR] Character limit exceeded. Max is {max_chars}, but new size would be {len(new_content)}. "
                f"Current memory usage:\n\n{snippet}\n\nPlease consolidate existing memories using the 'replace' action."
            )

        from src.core.workspace import WorkspaceManager

        mgr = WorkspaceManager(get_executor().workspace_root, get_executor().install_dir)
        mgr.backup_file(file_path)

        file_path.write_text(new_content, encoding="utf-8")

        return "[SYSTEM SUCCESS] USER memory updated (changes visible next session)."

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="plan",
    description="Structure your approach BEFORE acting on multi-step tasks. Write a step-by-step plan to plan.md. This persists across turns (unlike spoken plans which get truncated). Use this instead of narrating your plan in prose.",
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

            session_id = getattr(get_executor(), "session_id", None)
            if not session_id:
                return "[ERROR] Tool execution environment is missing session_id."

            plan_path = (
                get_executor().workspace_root
                / ".citrine"
                / "sessions"
                / session_id
                / "plan.md"
            )
            plan_path.parent.mkdir(parents=True, exist_ok=True)

            plan_path.write_text(content, encoding="utf-8")
            return "[SYSTEM SUCCESS] Successfully updated plan."
        except Exception as e:
            return f"[ERROR] Could not update plan: {e}"

    return await asyncio.to_thread(_blocking_io)
