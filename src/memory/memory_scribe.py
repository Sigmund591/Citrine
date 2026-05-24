# Citrine v0.0.7
# src/memory/memory_scribe.py
# Version: 1
# Purpose: Writes structured session data (turns and artifacts) to the session directory.
# Primary: MemoryScribe class managing session paths and file operations.

import os
import queue
import threading
from pathlib import Path
from datetime import datetime
from typing import Optional, Any
from src.memory.database import DatabaseManager

class MemoryScribe:
    def __init__(self, workspace_root: Path, session_id: str):
        self.workspace_root = Path(workspace_root)
        self.session_id = session_id
        self.db = DatabaseManager(self.workspace_root)
        
        # Route specifically to the session workspace folder
        self.global_memory_dir = self.workspace_root / ".citrine" / "memory"
        self.session_dir = self.workspace_root / ".citrine" / "workspace" / self.session_id
        self.turns_dir = self.session_dir / "turns"
        
        self.global_memory_dir.mkdir(parents=True, exist_ok=True)
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.turns_dir.mkdir(parents=True, exist_ok=True)
        
        # Ensure Global INDEX.md exists
        index_file = self.global_memory_dir / "INDEX.md"
        if not index_file.exists():
            index_file.write_text("# Master Memory Index\n\nNo memories consolidated yet.\n")
            
        # Ensure Global USER.md exists
        user_file = self.global_memory_dir / "USER.md"
        if not user_file.exists():
            user_file.write_text("# User Profile\n\nNo psychological or operational data collected yet.\n")
            
        # Level 2 Memory Structure
        self.general_file = self.global_memory_dir / "general.md"
        if not self.general_file.exists():
            self.general_file.write_text("# General Memory\n\nCross-project facts, preferences, and environment setups.\n")
            
        tools_dir = self.global_memory_dir / "tools"
        tools_dir.mkdir(parents=True, exist_ok=True)
        
        domain_dir = self.global_memory_dir / "domain"
        domain_dir.mkdir(parents=True, exist_ok=True)
        
        workflows_dir = self.global_memory_dir / "workflows"
        workflows_dir.mkdir(parents=True, exist_ok=True)
        
        # Build the index dynamically on init
        self.rebuild_index()

    def rebuild_index(self) -> None:
        """Dynamically rebuilds INDEX.md by scanning staging directories."""
        index_file = self.global_memory_dir / "INDEX.md"
        
        lines = [
            "# Master Memory Index",
            "",
            "| File | Description | Lines | Last Updated |",
            "|------|-------------|-------|--------------|"
        ]
        
        for category in ["domain", "tools", "workflows"]:
            cat_dir = self.global_memory_dir / category
            if not cat_dir.exists():
                continue
            for f in sorted(cat_dir.glob("*.md")):
                try:
                    stat = f.stat()
                    import datetime
                    mtime_str = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d")
                    line_count = sum(1 for _ in open(f, "r", encoding="utf-8"))
                    desc = f"{category.capitalize()} artifact"
                    lines.append(f"| {category}/{f.name} | {desc} | {line_count} | {mtime_str} |")
                except Exception:
                    pass
                    
        index_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _format_chat_history(self, chat_history: list[dict]) -> str:
        lines = []
        lines.append("\n## Chat History")
        for msg in chat_history:
            if msg.get("role") == "system": continue
            role = msg.get("role", "unknown").capitalize()
            turn = msg.get("turn")
            msg_timestamp = msg.get("timestamp")
            content = msg.get("raw_content", msg.get("content", ""))
            
            if turn is not None and msg_timestamp:
                lines.append(f"### [TURN {turn:02d}] [{msg_timestamp}] {role}")
            else:
                lines.append(f"### {role}")
            
            # Truncate extremely long tool outputs if they snuck into the timeline
            content_str = str(content)
            if role == "Tool" and len(content_str) > 500:
                content_str = content_str[:500] + "... (truncated)"
            
            lines.append(f"{content_str}")
        return "\n".join(lines)

    def create_turn_context(self, turn_id: str) -> Path:
        """Creates the directory structure for a new turn and returns the turn directory path."""
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d_%H%M")
        turn_dir_name = f"turn_{timestamp}_{turn_id}"
        turn_dir = self.turns_dir / turn_dir_name
        turn_dir.mkdir(parents=True, exist_ok=True)
        
        tool_results_dir = turn_dir / "tool_results"
        tool_results_dir.mkdir(parents=True, exist_ok=True)
        
        artifacts_dir = turn_dir / "Artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        
        return turn_dir

    def write_turn(self, turn_dir: Path, turn_id: str, user_goal: str, chat_history: Optional[list[dict[str, Any]]] = None) -> None:
        """Writes the turn state to a markdown log file."""
        now = datetime.now()
        
        filename = "turn.md"
        file_path = turn_dir / filename
        
        # Snapshot for thread safety
        chat_history_copy = list(chat_history) if chat_history else None
        
        lines = []
        lines.append(f"# Turn {turn_id}")
        lines.append(f"**Date:** {now.isoformat()}")
        lines.append(f"**User Goal:** {user_goal}")
        if chat_history_copy:
            lines.append(self._format_chat_history(chat_history_copy))
        try:
            file_path.write_text("\n".join(lines), encoding="utf-8")
        except OSError:
            pass

        try:
            history_text = self._format_chat_history(chat_history_copy) if chat_history_copy else ""
            self.db.conn.execute(
                "INSERT INTO turns_fts (turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?)",
                (turn_id, now.isoformat(), user_goal, history_text)
            )
            self.db.conn.commit()
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Failed to log turn to FTS: {e}")

    def write_artifact(self, safe_name: str, content: str, output_folder: str) -> str:
        """Writes a synthesized artifact to the output folder."""
        artifact_path = os.path.join(output_folder, safe_name)
        try:
            with open(artifact_path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError:
            pass

        try:
            category = Path(output_folder).name
            self.db.conn.execute(
                "INSERT INTO artifacts_fts (path, category, content) VALUES (?, ?, ?)",
                (str(artifact_path), category, content)
            )
            self.db.conn.commit()
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Failed to log artifact to FTS: {e}")

        return artifact_path

    def get_session_chronology(self) -> str:
        """
        Scans the turns directory, reads turn.md files chronologically,
        and builds a compact summary of goals and final assistant responses for all turns.
        """
        import re
        if not self.turns_dir.exists():
            return "No turns recorded."
            
        turn_dirs = sorted(self.turns_dir.glob("turn_*"))
        if not turn_dirs:
            return "No turns recorded."
            
        digest_parts = []
        for idx, td in enumerate(turn_dirs):
            turn_file = td / "turn.md"
            if not turn_file.exists():
                continue
                
            try:
                content = turn_file.read_text(encoding="utf-8")
                
                # Extract goal
                goal_match = re.search(r"\*\*User Goal:\*\*\s*(.*)", content)
                goal = goal_match.group(1).strip() if goal_match else "Unknown Goal"
                
                # Extract last Assistant response
                assistant_headers = list(re.finditer(r"^###\s+.*Assistant.*$", content, re.MULTILINE))
                if assistant_headers:
                    last_header = assistant_headers[-1]
                    assistant_response = content[last_header.end():].strip()
                else:
                    assistant_response = "No response recorded."
                    
                # Truncate assistant response to prevent overflowing context
                if len(assistant_response) > 1500:
                    assistant_response = assistant_response[:1500] + "... (truncated)"
                    
                digest_parts.append(
                    f"### Turn {idx + 1}\n"
                    f"**User Goal:** {goal}\n"
                    f"**Assistant Response:**\n{assistant_response}\n"
                )
            except Exception as e:
                digest_parts.append(f"### Turn {idx + 1}\n[Error reading turn: {e}]\n")
                
        return "\n".join(digest_parts)

