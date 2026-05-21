# Citrine v0.0.5
# src/tools/builtin/memory_ops.py
# Version: 1
# Purpose: Tools for interacting with Citrine's persistent memory and past sessions.

from src.tools.tool_executor import registry
from pydantic import BaseModel
from typing import Any
import os
import json
from pathlib import Path

from pydantic import BaseModel, Field

class UpdateScratchpadArgs(BaseModel):
    content: str = Field(..., description="The content to write to your scratchpad. This overwrites the existing content.")

@registry.register(
    name="update_scratchpad",
    description="Write to your current session's scratchpad. This is your short-term memory that will be preserved for future sessions.",
    schema=UpdateScratchpadArgs
)
def update_scratchpad(content: str, context: Any = None) -> str:
    try:
        session_dir = getattr(context, "session_dir", None)
        if not session_dir:
            sessions_dir = context.workspace_root / ".citrine" / "memory" / "sessions"
            sessions_dir.mkdir(parents=True, exist_ok=True)
            session_dirs = sorted([d for d in sessions_dir.iterdir() if d.is_dir()])
            if session_dirs:
                session_dir = session_dirs[-1]
            else:
                from datetime import datetime
                session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
                session_dir = sessions_dir / session_id
                session_dir.mkdir(parents=True, exist_ok=True)
        
        session_dir.mkdir(parents=True, exist_ok=True)
        scratchpad = session_dir / "scratchpad.md"
        scratchpad.write_text(content, encoding="utf-8")
        return "Scratchpad successfully updated."
    except Exception as e:
        return f"[ERROR] Could not update scratchpad: {e}"


class RecallSessionArgs(BaseModel):
    offset: int = Field(default=1, description="How many sessions to go back. 1 is the most recent past session, 2 is the one before that, etc.")

@registry.register(
    name="recall_past_session",
    description="Recall the user's goals and final outputs from a previous session.",
    schema=RecallSessionArgs
)
def recall_past_session(offset: int = 1, context: Any = None) -> str:
    try:
        if not hasattr(context, "workspace_root"):
            return "[ERROR] ToolExecutor context missing workspace_root."
            
        sessions_dir = context.workspace_root / ".citrine" / "memory" / "sessions"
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
        
        output = f"--- Previous Session: {target_session.name} (Offset: {offset}) ---\n\n"
        
        # Look for scratchpad
        scratchpad = target_session / "scratchpad.md"
        if scratchpad.exists():
            output += f"--- Scratchpad ---\n{scratchpad.read_text(encoding='utf-8')}\n\n"
            
        # Read the telemetry/turns to get the final goal
        turns_dir = target_session / "turns"
        if turns_dir.exists():
            turns = sorted([f for f in turns_dir.iterdir() if f.name.endswith("_telemetry.jsonl")])
            if turns:
                goals = []
                for turn_file in turns:
                    try:
                        lines = turn_file.read_text(encoding="utf-8").splitlines()
                        for line in lines:
                            data = json.loads(line)
                            if data.get("event") == "TURN_START" and "user_goal" in data:
                                goals.append(data["user_goal"])
                    except Exception:
                        pass
                
                if goals:
                    output += "--- User Goals From Session ---\n"
                    for i, goal in enumerate(goals):
                        output += f"{i+1}. {goal}\n"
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
                            last_msg = "\n".join(chat_lines[-5:]) if len(chat_lines) > 5 else "\n".join(chat_lines)
                            output += f"Artifact [{art.name}] ending with:\n{last_msg}\n\n"
                        except Exception:
                            pass
                    else:
                        output += f"Artifact [{art.name}]: {len(art.read_bytes())} bytes\n"

        return output
    except Exception as e:
        return f"[ERROR] Could not recall last session: {e}"
