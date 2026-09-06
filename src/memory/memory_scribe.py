# Citrine v0.3.0
# src/memory/memory_scribe.py
# Purpose: Session filesystem layout and structured data persistence.
# Primary: MemoryScribe
#

import asyncio
import os
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional, Any
from src.memory.database import DatabaseManager
from src.core.schemas import TurnEvent
from src.utils import llm_utils


import yaml


class MemoryScribe:
    def __init__(self, workspace_root: Path, session_id: str):
        self.workspace_root = Path(workspace_root)
        self.session_id = session_id
        self.db = DatabaseManager(self.workspace_root)

        self.global_memory_dir = self.workspace_root / ".citrine" / "memory"
        self.session_dir = (
            self.workspace_root / ".citrine" / "sessions" / self.session_id
        )
        self.turns_dir = self.session_dir / "turns"

        self.global_memory_dir.mkdir(parents=True, exist_ok=True)
        # NOTE: session_dir is NOT created here — it is lazily created by
        # create_turn_context() when the first turn starts, so that opening
        # the app without sending a prompt does not leave an empty session folder.

        from src.core import config as citrine_config

        self.staging_dirs = citrine_config.get(
            "memory.staging_dirs", ["domain", "tools"]
        )

        for d in self.staging_dirs:
            (self.global_memory_dir / d).mkdir(parents=True, exist_ok=True)

    async def initialize(self) -> None:
        """Initializes the async database connection and rebuilds index."""
        async with self.db.session():
            pass
        await asyncio.to_thread(self.rebuild_index)

    def consolidate(self) -> None:
        """Deterministic exit-time consolidation: rebuild the MEMORY.md index.

        FTS tables are maintained per-turn in write_turn/write_artifact, so
        no other work is needed — no LLM calls, no failure modes, instant
        shutdown.
        """
        self.rebuild_index()

    def rebuild_index(self) -> None:
        """Instance method that delegates to the static implementation."""
        MemoryScribe.rebuild_memory_index(self.global_memory_dir, self.staging_dirs)

    @staticmethod
    def parse_frontmatter(content: str) -> tuple[dict[str, Any], str]:
        """Extract YAML frontmatter and body from a markdown document.

        Supports Google's Open Knowledge Format (OKF).
        Returns a tuple of (metadata_dict, body_text). If no valid frontmatter
        exists or YAML parsing fails, metadata_dict is empty and body_text is
        the original content.
        """
        stripped = content.strip()
        if not stripped.startswith("---"):
            return {}, content

        parts = stripped.split("---", 2)
        if len(parts) < 3:
            return {}, content

        frontmatter_raw = parts[1]
        body = parts[2].lstrip("\r\n")

        try:
            data = yaml.safe_load(frontmatter_raw)
            if isinstance(data, dict):
                return data, body
        except Exception:
            pass

        return {}, content

    @staticmethod
    def rebuild_memory_index(global_memory_dir: Path, staging_dirs: list[str]) -> None:
        """Dynamically rebuilds MEMORY.md as an index of the staging dirs.

        Supports OKF-compliant concept documents with YAML frontmatter (type,
        title, description, tags), while retaining robust fallback extraction
        for legacy Markdown documents without frontmatter.
        """
        lines = [
            "# Citrine Memory Index",
            "Semantic routing table for long-term memory. Read a file with `file_system_op` when its topic matches your current task.",
            "Each entry shows: **filename** — title, then a brief summary of contents.",
            "",
        ]

        for folder in staging_dirs:
            folder_path = global_memory_dir / folder

            if folder_path.exists() and folder_path.is_dir():
                md_files = sorted(list(folder_path.rglob("*.md")))
                if md_files:
                    lines.append(f"## {folder.capitalize()} (.citrine/memory/{folder}/)")
                    for f in md_files:
                        rel_path = f.relative_to(folder_path)
                        full_rel_path = f".citrine/memory/{folder}/{rel_path}"
                        try:
                            content = f.read_text(encoding="utf-8").strip()
                            meta, body = MemoryScribe.parse_frontmatter(content)

                            # 1. Determine Title
                            title = ""
                            if meta.get("title"):
                                title = str(meta["title"]).strip()
                            if not title:
                                # Fallback: scan body for first markdown header
                                search_text = body if body else content
                                for line in search_text.splitlines():
                                    trimmed = line.strip()
                                    if trimmed.startswith("#"):
                                        title = trimmed.lstrip("# ").strip()
                                        break
                            if not title:
                                title = f.stem.replace("_", " ").title()

                            # 2. Determine Summary/Description
                            summary = ""
                            if meta.get("description"):
                                summary = str(meta["description"]).strip()
                            if not summary:
                                # Fallback: scan body for first non-heading, non-separator line
                                search_text = body if body else content
                                for cl in search_text.splitlines():
                                    cl = cl.strip()
                                    if cl and not cl.startswith("#") and not cl.startswith("---"):
                                        summary = llm_utils.truncate_head(
                                            cl, 120, suffix=""
                                        )  # Cap at 120 chars
                                        break

                            # 3. Format Entry (Option A: OKF Type badge + Title + Description + Tags)
                            concept_type = meta.get("type")
                            type_badge = f"`[{concept_type}]` " if concept_type else ""

                            lines.append(f"- **`{full_rel_path}`** {type_badge}— {title}".strip())
                            if summary:
                                lines.append(f"  _{summary}_")

                            tags = meta.get("tags")
                            if tags and isinstance(tags, list):
                                tag_str = ", ".join(str(t) for t in tags)
                                lines.append(f"  `tags: [{tag_str}]`")
                        except OSError:
                            lines.append(f"- `{full_rel_path}`")
                    lines.append("")

        memory_file = global_memory_dir / "MEMORY.md"
        try:
            memory_file.write_text("\n".join(lines), encoding="utf-8")
        except OSError as e:
            import logging

            logging.getLogger(__name__).error(f"Failed to rebuild MEMORY.md: {e}")

    @staticmethod
    def validate_okf_conformance(
        global_memory_dir: Path, staging_dirs: list[str]
    ) -> dict[str, Any]:
        """Validates all markdown concepts in staging dirs against OKF conformance rules.

        According to OKF §9, every concept file MUST have:
        1. A parseable YAML frontmatter block.
        2. A non-empty 'type' field.

        Returns:
            dict with 'conformant' (list of paths), 'non_conformant' (dict of path -> reason),
            'total_files', and 'conformance_rate'.
        """
        conformant: list[str] = []
        non_conformant: dict[str, str] = {}
        total = 0

        for folder in staging_dirs:
            folder_path = global_memory_dir / folder
            if folder_path.exists() and folder_path.is_dir():
                for f in sorted(list(folder_path.rglob("*.md"))):
                    if f.name in ("index.md", "log.md", "MEMORY.md"):
                        continue
                    total += 1
                    rel_path = str(f.relative_to(global_memory_dir))
                    try:
                        content = f.read_text(encoding="utf-8").strip()
                        meta, _ = MemoryScribe.parse_frontmatter(content)
                        if not meta:
                            non_conformant[rel_path] = "Missing or unparseable YAML frontmatter"
                        elif not meta.get("type"):
                            non_conformant[rel_path] = "Missing required 'type' field in frontmatter"
                        else:
                            conformant.append(rel_path)
                    except Exception as e:
                        non_conformant[rel_path] = f"Read error: {e}"

        conformance_rate = (len(conformant) / total) if total > 0 else 1.0
        return {
            "total_files": total,
            "conformant": conformant,
            "non_conformant": non_conformant,
            "conformance_rate": conformance_rate,
        }

    def format_events(self, events: list) -> str:
        """Render TurnEvents as the human-readable ## Chat History block.

        Consumes SessionLog events directly (raw content, no v1 wrappers).
        Notices render under their own label so system nudges are
        distinguishable from real user input in turn.md and FTS text.
        """
        lines = ["\n## Chat History"]
        for e in events:
            role = "System Notice" if e.kind == "notice" else e.kind.capitalize()
            if e.timestamp:
                lines.append(f"### [TURN {e.turn:02d}] [{e.timestamp}] {role}")
            else:
                lines.append(f"### {role}")

            content_str = str(e.content or "")
            # Truncate extremely long tool outputs if they snuck into the timeline
            if e.kind == "tool":
                content_str = llm_utils.truncate_head(content_str, 500)
            lines.append(content_str)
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

    async def write_turn(
        self,
        turn_dir: Path,
        turn_id: str,
        user_goal: str,
        session_log: Optional[Any] = None,
    ) -> None:
        """Writes the turn state to a markdown log file."""
        now = datetime.now()

        filename = "turn.md"
        file_path = turn_dir / filename

        # turn.md: only include messages from THIS turn, not the full cumulative history.
        # The full history is preserved in chat_history.json for session restoration.
        current_turn_events = None
        if session_log and session_log.events:
            max_turn = max((e.turn for e in session_log.events), default=0)
            current_turn_events = [
                e for e in session_log.events if e.turn == max_turn
            ]

        lines = []
        lines.append(f"# Turn {turn_id}")
        lines.append(f"**Date:** {now.isoformat()}")
        lines.append(f"**User Goal:** {user_goal}")
        if current_turn_events:
            lines.append(self.format_events(current_turn_events))
        try:
            def _write_files():
                file_path.write_text("\n".join(lines), encoding="utf-8")
                if session_log:
                    import json
                    json_path = turn_dir / "chat_history.json"
                    json_path.write_text(
                        json.dumps(session_log.to_disk(), indent=2), encoding="utf-8"
                    )
            await asyncio.to_thread(_write_files)
        except OSError as e:
            import logging

            logging.getLogger(__name__).warning(
                f"Failed to write turn artifacts to {turn_dir}: {e}"
            )

        try:
            history_text = ""
            if session_log:
                history_text = self.format_events(session_log.events)
            async with self.db.session() as conn:
                await conn.execute(
                    "INSERT INTO turns_fts (turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?)",
                    (turn_id, now.isoformat(), user_goal, history_text),
                )
                await conn.commit()
        except Exception as e:
            import logging

            logging.getLogger(__name__).error(f"Failed to log turn to FTS: {e}")

    async def archive_if_large(
        self, tool_name: str, result: str, output_folder: str, max_chars: int
    ) -> str:
        """Archive an oversized tool result to disk, returning a truncated stand-in.

        Mirrors the tool-result cap policy (Layer 1 of the context hygiene
        pipeline, see docs/REACT_LOOP.md): results over `max_chars` are saved
        in full as an artifact under `tool_results/` (a sibling of
        `output_folder`, the turn's Artifacts dir) and replaced with a
        truncated excerpt plus a pointer to the saved file. Results at or
        under the limit are returned unchanged.
        """
        if len(result) <= max_chars:
            return result

        safe_name = f"tool_out_{tool_name}_{uuid.uuid4().hex[:8]}.txt"
        tool_results_path = str(Path(output_folder).parent / "tool_results")
        out_path = await self.write_artifact(safe_name, result, tool_results_path)

        compact = llm_utils.truncate_output(result, max_chars=max_chars)
        return (
            compact
            + f"\n<system_notice>OUTPUT TOO LARGE: The full output ({len(result)} chars) was saved to "
            f"{out_path}. Do not re-run the same command. Instead, use grep/search tools, or read specific line ranges.</system_notice>\n"
        )

    async def write_artifact(
        self, safe_name: str, content: str, output_folder: str
    ) -> str:
        """Writes a synthesized artifact to the output folder."""
        artifact_path = os.path.join(output_folder, safe_name)
        def _write():
            with open(artifact_path, "w", encoding="utf-8") as f:
                f.write(content)

        try:
            await asyncio.to_thread(_write)
        except OSError as e:
            import logging

            logging.getLogger(__name__).warning(
                f"Failed to write artifact {safe_name} to {output_folder}: {e}"
            )

        try:
            category = Path(output_folder).name
            async with self.db.session() as conn:
                await conn.execute(
                    "INSERT INTO artifacts_fts (path, category, content) VALUES (?, ?, ?)",
                    (artifact_path, category, content),
                )
                await conn.commit()
        except Exception as e:
            import logging

            logging.getLogger(__name__).error(f"Failed to log artifact to FTS: {e}")

        return artifact_path

    async def log_raw_request(self, user_goal: str, turn_count: int) -> None:
        """Appends the user request to session_raw.log in a background thread."""
        def _write():
            raw_log_file = self.session_dir / "session_raw.log"
            timestamp_now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(raw_log_file, "a", encoding="utf-8") as f:
                f.write(
                    f"\n\n=== TURN {turn_count} | USER REQUEST | {timestamp_now} ===\n"
                )
                f.write(user_goal)

        try:
            await asyncio.to_thread(_write)
        except OSError as e:
            import logging
            logging.getLogger(__name__).warning(f"Failed to write raw request to session_raw.log: {e}")

    async def log_raw_response(self, raw_text: str, current_turn: int, tool_calls: Optional[list] = None) -> None:
        """Appends the model response to session_raw.log in a background thread."""
        def _write():
            import json
            raw_log_file = self.session_dir / "session_raw.log"
            timestamp_now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(raw_log_file, "a", encoding="utf-8") as f:
                f.write(
                    f"\n\n=== TURN {current_turn} | MODEL RESPONSE | {timestamp_now} ===\n"
                )
                f.write(raw_text)
                if tool_calls:
                    f.write(f"\n[Tool Calls: {json.dumps(tool_calls)}]\n")

        try:
            await asyncio.to_thread(_write)
        except OSError as e:
            import logging
            logging.getLogger(__name__).warning(f"Failed to write raw response to session_raw.log: {e}")
