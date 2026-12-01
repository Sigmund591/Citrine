# Citrine
# src/memory/memory_scribe.py
# Purpose: Single source of truth for `.citrine/memory/` layout, `MEMORY.md` index generation,
#          and Git auto-commits (`MemoryScribe.sync_memory_file()`). Owns scratchpad scrubbing
#          (`clear_scratchpad()`) and session directory initialization.
# Primary: MemoryScribe, clear_scratchpad
#

import asyncio
import logging
import os
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import orjson
import yaml

from src.core.paths import get_memory_dir, get_session_dir, get_turns_dir
from src.core.schemas import ToolCall
from src.memory.database import DatabaseManager
from src.memory.paths import get_scratchpad_path
from src.utils import llm_utils

logger = logging.getLogger("citrine.memory.scribe")


class MemoryScribe:
    def __init__(self, workspace_root: Path, session_id: str):
        self.workspace_root = Path(workspace_root)
        self.session_id = session_id
        self.db = DatabaseManager(self.workspace_root)

        self.global_memory_dir = get_memory_dir(self.workspace_root)
        self.session_dir = get_session_dir(self.workspace_root, self.session_id)
        self.turns_dir = get_turns_dir(self.session_dir)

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

    @property
    def scratchpad_path(self) -> Path:
        """Return the path to this session's scratchpad.md."""
        path = get_scratchpad_path(self, session_dir=self.session_dir)
        return path if path is not None else (self.session_dir / "scratchpad.md")

    def clear_scratchpad(self) -> None:
        """Clear or truncate the active session's scratchpad.md file."""
        sp_file = self.scratchpad_path
        try:
            if sp_file.exists():
                sp_file.write_text("", encoding="utf-8")
        except OSError as e:
            logger.warning("Failed to clear scratchpad at %s: %s", sp_file, e)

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
            "Semantic routing table for long-term memory. Read a file with `read_file` when its topic matches your current task.",
            "Each entry shows: **filename** — title, then a brief summary of contents.",
            "",
        ]

        memory_root_resolved = global_memory_dir.resolve()
        for folder in staging_dirs:
            folder_path = global_memory_dir / folder

            if folder_path.exists() and folder_path.is_dir():
                md_files = sorted(list(folder_path.rglob("*.md")))
                safe_md_files: list[Path] = []
                for f in md_files:
                    try:
                        resolved_f = f.resolve()
                    except OSError:
                        continue
                    if resolved_f.is_file() and resolved_f.is_relative_to(memory_root_resolved):
                        safe_md_files.append(f)
                if safe_md_files:
                    lines.append(f"## {folder.capitalize()} (.citrine/memory/{folder}/)")
                    for f in safe_md_files:
                        rel_path = f.relative_to(folder_path)
                        full_rel_path = f".citrine/memory/{folder}/{rel_path}"
                        try:
                            content = f.read_text(encoding="utf-8").strip()
                            meta, body = MemoryScribe.parse_frontmatter(content)

                            # 1. Determine Title
                            title = ""
                            if meta.get("title"):
                                title = str(meta["title"]).strip()

                            # 2. Determine Summary/Description
                            summary = ""
                            if meta.get("description"):
                                summary = str(meta["description"]).strip()

                            # 3. Single-pass fallback scan for title and summary
                            if not title or not summary:
                                search_text = body if body else content
                                for line in search_text.splitlines():
                                    trimmed = line.strip()
                                    if not title and trimmed.startswith("#"):
                                        title = trimmed.lstrip("# ").strip()
                                    elif not summary and trimmed and not trimmed.startswith("#") and not trimmed.startswith("---"):
                                        summary = llm_utils.truncate_head(
                                            trimmed, 120, suffix=""
                                        )  # Cap at 120 chars
                                    if title and summary:
                                        break

                            if not title:
                                title = f.stem.replace("_", " ").title()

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
            logger.error(f"Failed to rebuild MEMORY.md: {e}")

    @classmethod
    async def sync_memory_file(
        cls,
        workspace_root: Path,
        resolved_path: Path,
        action: str = "write",
    ) -> bool:
        """If resolved_path is a memory document in .citrine/memory/, rebuild MEMORY.md and optionally commit.

        Rebuilding MEMORY.md ensures live index updates without requiring an application restart.
        Git commit is opt-in via `memory.git_versioning: true` in config.yaml.

        Returns True if the path was a recognized memory document that was synchronized, False otherwise.
        """
        try:
            memory_dir = get_memory_dir(workspace_root)
            if not resolved_path.is_relative_to(memory_dir):
                return False

            parts = resolved_path.relative_to(memory_dir).parts
            if "sessions" in parts or "turns" in parts:
                return False

            # Avoid recursive rebuild if the modified file is MEMORY.md itself
            if resolved_path.name == "MEMORY.md":
                return False

            # 1. Rebuild MEMORY.md index immediately so changes reflect in real time
            from src.core import config as citrine_config

            staging_dirs = citrine_config.get(
                "memory.staging_dirs", ["domain", "tools"]
            )
            await asyncio.to_thread(cls.rebuild_memory_index, memory_dir, staging_dirs)

            # 2. Atomic commit if git versioning is enabled
            if citrine_config.get("memory.git_versioning", False):
                rel_name = resolved_path.relative_to(memory_dir)
                await asyncio.to_thread(cls._git_commit_memory, memory_dir, rel_name, action)

            return True
        except Exception as e:
            logger.warning("Failed to sync memory file %s: %s", resolved_path, e)
            return False

    @staticmethod
    def _git_commit_memory(memory_dir: Path, rel_name: str | Path, action: str) -> None:
        """Atomically stage and commit memory changes if git is available."""
        try:
            subprocess.run(
                ["git", "add", "."],
                cwd=str(memory_dir),
                capture_output=True,
                check=False,
            )
            subprocess.run(
                ["git", "commit", "-m", f"Auto-memory: {action} {rel_name}"],
                cwd=str(memory_dir),
                capture_output=True,
                check=False,
            )
        except (subprocess.SubprocessError, OSError) as e:
            logger.warning("Failed to auto-commit memory changes in %s: %s", memory_dir, e)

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

        memory_root_resolved = global_memory_dir.resolve()
        for folder in staging_dirs:
            folder_path = global_memory_dir / folder
            if folder_path.exists() and folder_path.is_dir():
                for f in sorted(list(folder_path.rglob("*.md"))):
                    if f.name in ("index.md", "log.md", "MEMORY.md"):
                        continue
                    try:
                        resolved_f = f.resolve()
                    except OSError:
                        continue
                    if not (resolved_f.is_file() and resolved_f.is_relative_to(memory_root_resolved)):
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
        System notices render under their own label so they are
        distinguishable from real user input in turn.md and FTS text.
        """
        lines = ["\n## Chat History"]
        for e in events:
            role = "System Notice" if e.kind == "system_notice" else e.kind.capitalize()
            if e.timestamp:
                lines.append(f"### [TURN {e.turn:02d}] [{e.timestamp}] {role}")
            else:
                lines.append(f"### {role}")

            content_str = str(e.display_text)
            # Truncate extremely long tool outputs if they snuck into the timeline
            if e.kind == "tool":
                content_str = llm_utils.truncate_head(content_str, 500)
            lines.append(content_str)
        return "\n".join(lines)

    def create_turn_context(self, turn_id: str) -> Path:
        """Creates the directory structure for a new turn and returns the turn directory path."""
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d_%H%M%S")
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
        session_log: Any | None = None,
    ) -> None:
        """Writes the turn state to a markdown log file."""
        now = datetime.now()

        filename = "turn.md"
        file_path = turn_dir / filename

        # turn.md: only include messages from THIS turn, not the full cumulative history.
        # The full history is preserved in chat_history.json for session restoration.
        current_turn_events = None
        if session_log and session_log.events:
            max_turn = session_log.latest_turn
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
                    json_path = turn_dir / "chat_history.json"
                    json_path.write_bytes(
                        orjson.dumps(session_log.to_disk(), option=orjson.OPT_INDENT_2)
                    )
            await asyncio.to_thread(_write_files)
        except OSError as e:
            import logging

            logging.getLogger(__name__).warning(
                f"Failed to write turn artifacts to {turn_dir}: {e}"
            )

        try:
            history_text = ""
            if current_turn_events:
                history_text = self.format_events(current_turn_events)
            async with self.db.session() as conn:
                await conn.execute(
                    "INSERT INTO turns_fts (session_id, turn_id, timestamp, user_goal, chat_history) VALUES (?, ?, ?, ?, ?)",
                    (self.session_id, turn_id, now.isoformat(), user_goal, history_text),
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

    async def log_raw_response(self, raw_text: str, current_turn: int, tool_calls: list[ToolCall] | None = None) -> None:
        """Appends the model response to session_raw.log in a background thread."""
        def _write():
            raw_log_file = self.session_dir / "session_raw.log"
            timestamp_now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(raw_log_file, "a", encoding="utf-8") as f:
                f.write(
                    f"\n\n=== TURN {current_turn} | MODEL RESPONSE | {timestamp_now} ===\n"
                )
                if not raw_text.strip():
                    f.write("[EMPTY MODEL RESPONSE — 0 characters emitted]\n")
                else:
                    f.write(raw_text)
                if tool_calls:
                    f.write(f"\n[Tool Calls: {orjson.dumps(tool_calls, default=str).decode()}]\n")

        try:
            await asyncio.to_thread(_write)
        except OSError as e:
            import logging
            logging.getLogger(__name__).warning(f"Failed to write raw response to session_raw.log: {e}")


def clear_scratchpad(
    scribe: Any = None,
    session_dir: Path | str | None = None,
) -> None:
    """Clear or truncate the active session's scratchpad.md file.

    Convenience authority for scratchpad wiping across orchestration
    and recovery layers (TUI, Web, rollback).

    Args:
        scribe: MemoryScribe instance or duck-typed object exposing clear_scratchpad or session_dir.
        session_dir: Optional session directory path if scribe is omitted.
    """
    if scribe is not None and hasattr(scribe, "clear_scratchpad") and callable(scribe.clear_scratchpad):
        try:
            scribe.clear_scratchpad()
        except Exception as e:
            logger.warning("Failed to invoke clear_scratchpad on scribe: %s", e)

    sp_file = get_scratchpad_path(scribe=scribe, session_dir=session_dir)
    if sp_file and sp_file.exists():
        try:
            sp_file.write_text("", encoding="utf-8")
        except OSError as e:
            logger.warning("Failed to clear scratchpad at %s: %s", sp_file, e)
