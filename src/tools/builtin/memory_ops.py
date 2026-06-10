from typing import Annotated
# Citrine v0.0.9
# src/tools/builtin/memory_ops.py
# Version: 1
# Purpose: Tools for interacting with Citrine's persistent memory and past sessions.

from src.tools.tool_executor import mcp, get_executor
from pydantic import BaseModel, Field
import json


class RecallSessionArgs(BaseModel):
    offset: int = Field(
        default=1,
        description="How many sessions to go back. 1 is the most recent past session, 2 is the one before that, etc.",
    )


@mcp.tool(name="recall_past_session", description="Recall the user's goals and final outputs from a previous session.")
def recall_past_session(offset: int = 1) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] ToolExecutor get_executor() missing workspace_root."

        sessions_dir = get_executor().workspace_root / ".citrine" / "sessions"
        if not sessions_dir.exists():
            return "[SYSTEM NOTICE] No previous sessions found."

        session_dirs = sorted([d for d in sessions_dir.iterdir() if d.is_dir()])
        past_sessions_count = len(session_dirs) - 1

        if past_sessions_count < 1:
            return "[SYSTEM NOTICE] No previous sessions found (only the current session exists)."

        if offset < 1:
            offset = 1

        if past_sessions_count < offset:
            return f"[SYSTEM NOTICE] Cannot go back {offset} sessions. Only {past_sessions_count} past session(s) available."

        target_session = session_dirs[-(offset + 1)]

        output = (
            f"--- Previous Session: {target_session.name} (Offset: {offset}) ---\n\n"
        )

        # Look for scratchpad
        scratchpad = target_session / "session_summary.md"
        if scratchpad.exists():
            output += (
                f"--- Scratchpad ---\n{scratchpad.read_text(encoding='utf-8')}\n\n"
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
                            if (
                                data.get("event") == "TURN_START"
                                and "user_goal" in data
                            ):
                                goals.append(data["user_goal"])
                    except Exception:
                        pass

                if goals:
                    output += "--- User Goals From Session ---\n"
                    for i, goal in enumerate(goals):
                        output += f"{i + 1}. {goal}\n"
                    output += "\n"

        # Also check output artifacts
        output_dir = target_session / "output"
        if output_dir.exists():
            artifacts = sorted([f for f in output_dir.iterdir() if f.is_file()])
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
    except Exception as e:
        return f"[ERROR] Could not recall last session: {e}"


class RememberArgs(BaseModel):
    action: str = Field(
        ..., description="Action to perform: 'add', 'replace', or 'remove'."
    )
    fact: str = Field(default="", description="The new fact to add or replace.")
    old_text: str = Field(
        default="",
        description="Substring matching the old entry (required for replace/remove).",
    )


@mcp.tool(name="remember_fact", description="Update the user's permanent profile. Do NOT use as an event log or scratchpad. Edits instantly save to disk but don't appear in the current session prompt.")
def remember_fact(action: str, fact: Annotated[str, Field(description="The new fact to add or replace.")] = "", old_text: str = "") -> str:
    file_path = get_executor().install_dir / ".citrine" / "memory" / "USER.md"
    max_chars = 4096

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
        snippet = content[:500] + "\n...(truncated)" if len(content) > 500 else content
        return (
            f"[ERROR] Character limit exceeded. Max is {max_chars}, but new size would be {len(new_content)}. "
            f"Current memory usage:\n\n{snippet}\n\nPlease consolidate existing memories using the 'replace' action."
        )

    from src.core.workspace import WorkspaceManager
    mgr = WorkspaceManager(get_executor().workspace_root, get_executor().install_dir)
    mgr.backup_file(file_path)

    file_path.write_text(new_content, encoding="utf-8")

    return "[SYSTEM SUCCESS] USER memory updated (changes visible next session)."


class UpdateScratchpadArgs(BaseModel):
    content: str = Field(..., description="The full markdown content to write into the scratchpad.")


@mcp.tool(name="update_scratchpad", description="Update the live scratchpad to track 'Things I am currently working on this hour'.")
def update_scratchpad(content: Annotated[str, Field(description="The full markdown content to write into the scratchpad.")]) -> str:
    try:
        if not hasattr(get_executor(), "workspace_root"):
            return "[ERROR] ToolExecutor get_executor() missing workspace_root."
        
        session_id = getattr(get_executor(), "session_id", None)
        if not session_id:
            return "[ERROR] ToolExecutor get_executor() missing session_id."
            
        scratchpad_path = get_executor().workspace_root / ".citrine" / "sessions" / session_id / "scratchpad.md"
        scratchpad_path.parent.mkdir(parents=True, exist_ok=True)
        
        scratchpad_path.write_text(content, encoding="utf-8")
        return "[SYSTEM SUCCESS] Successfully updated scratchpad."
    except Exception as e:
        return f"[ERROR] Could not update scratchpad: {e}"
