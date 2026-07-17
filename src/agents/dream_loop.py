# Citrine v0.2.0
# src/agents/dream_loop.py
# Version: 2
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.
#          Inherits shared scaffolding from BackgroundAgent.
#
# Owns:
#   - Reading raw session logs and synthesizing them into staging memories.
#   - The Librarian routine: promoting staging files into permanent domain artifacts.
#   - Writing markdown pointer stubs for promoted files.
#
# Does NOT own:
#   - Daemon orchestration, sleep loops, or idle timeouts (daemon.py).
#   - Session directory layouts or `.dreamed` state flags (memory_scribe.py).

from dataclasses import dataclass, field
import itertools
import shutil
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from src.agents.background_agent import BackgroundAgent

@dataclass
class DreamResult:
    successful_sessions: list[Path] = field(default_factory=list)
    failed_sessions: list[Path] = field(default_factory=list)
    empty_sessions: list[Path] = field(default_factory=list)
    files_written: list[Path] = field(default_factory=list)

@dataclass
class LibrarianResult:
    promoted_files: list[Path] = field(default_factory=list)
    created_artifacts: list[Path] = field(default_factory=list)


class DreamLoop(BackgroundAgent):
    """Reads session logs and synthesises them into staging memory files
    and the user profile.  The Librarian phase promotes mature staging files
    into permanent grimoire artifacts.
    """

    _logger_name = "dream_loop"

    def __init__(self, workspace_root: Path, install_dir: Path):
        super().__init__(workspace_root, install_dir)

        self.index_file = self.memory_dir / "MEMORY.md"
        self.user_file = self.install_dir / ".citrine" / "memory" / "USER.md"

        # memory.* lives at the TOP level of config.yaml (like the daemon and
        # MemoryScribe read it) — not under kernel:, which only holds transport
        # and generation settings such as dreamer_temperature.
        from src.core import config as citrine_config

        self.dreamer_temperature: float = self.kernel.config.get("dreamer_temperature", 0.7)
        self.promotion_threshold: int = int(citrine_config.get("memory.promotion_threshold", 100))

        self.configured_dirs: list[str] = citrine_config.get("memory.staging_dirs", ["domain", "tools"])
        self.staging_dirs: list[Path] = [self.memory_dir / d for d in self.configured_dirs]

        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self._attach_rotating_log(self.memory_dir / "dream_telemetry.log")

    # ── Dream pass ────────────────────────────────────────────────────────────

    async def run(self, session_files: list[Path]) -> DreamResult:
        result = DreamResult()
        if not session_files:
            return result

        # Step 1: Orient (Read the Index & User Profile)
        index_content = ""
        if self.index_file.exists():
            index_content = self.index_file.read_text(encoding="utf-8")

        user_content = ""
        if self.user_file.exists():
            user_content = self.user_file.read_text(encoding="utf-8")

        # Step 1b: Read existing staging files so the LLM can merge rather than duplicate
        staging_content = ""
        for staging_dir in self.staging_dirs:
            if staging_dir.exists():
                for staging_file in sorted(staging_dir.glob("*.md")):
                    try:
                        rel = staging_file.relative_to(self.memory_dir)
                        content = staging_file.read_text(encoding="utf-8")
                        staging_content += f"\n\n--- {rel} (existing, {len(content.splitlines())} lines) ---\n"
                        staging_content += content
                    except Exception:
                        pass

        # Step 2: Consolidate (Read the Session Logs)
        sessions_content = ""
        from src.memory.memory_scribe import MemoryScribe

        for session_dir in session_files:
            try:
                session_id = session_dir.name
                scribe = MemoryScribe(self.workspace_root, session_id)
                chronology = scribe.get_session_chronology()
                sessions_content += f"\n\n--- Session: {session_id} ---\n"
                sessions_content += chronology
            except Exception as e:
                self.logger.error(f"Error reading chronology for {session_dir}: {e}")

        # Step 3: Prune & Update (The LLM Call)
        dream_prompt_file = self.prompts_dir / "dream.md"
        dream_system = (
            dream_prompt_file.read_text(encoding="utf-8")
            if dream_prompt_file.exists()
            else (
                "You are performing a dream - a reflective pass over your memory files. "
                "Synthesize what you've learned recently into durable, well-organized memories "
                "so that future sessions can orient quickly."
            )
        )
        dream_system += (
            "\nPrefer appending new observations to USER.md using the append_user_profile "
            "tool rather than completely overwriting it."
        )

        staging_section = (
            f"\n\n=== EXISTING STAGING FILES ===\n{staging_content}"
            if staging_content
            else ""
        )
        memory_section = (
            f"=== CURRENT MEMORY.MD ===\n{index_content}\n\n" if index_content else ""
        )

        prompt = (
            f"[SYSTEM: MASTER PROMPT]\n"
            f"You are performing a dream - a reflective, asynchronous pass over your recent session memory files.\n\n"
            f"{memory_section}"
            f"=== CURRENT USER.MD ===\n{user_content}"
            f"{staging_section}\n\n"
            f"=== RECENT SESSION LOGS ===\n{sessions_content}\n\n"
            f"=== PROTOCOL & OUTPUT FORMAT ===\n{dream_system}\n\n"
        )

        tools = [
            {
                "type": "function",
                "function": {
                    "name": "update_user_profile",
                    "description": "Update the persistent psychological dossier on the user.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "content": {
                                "type": "string",
                                "description": "The full updated markdown content for USER.md",
                            },
                            "source_session_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The session IDs that provided this knowledge",
                            }
                        },
                        "required": ["content", "source_session_ids"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "append_user_profile",
                    "description": "Append new observations to the persistent psychological dossier on the user without overwriting existing content.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "content": {
                                "type": "string",
                                "description": "The new markdown content to append to USER.md",
                            },
                            "source_session_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The session IDs that provided this knowledge",
                            }
                        },
                        "required": ["content", "source_session_ids"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "append_staging_memory",
                    "description": "Append new topic-specific knowledge to a staging file.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": f"Relative path under memory directory (e.g. {self.configured_dirs[0]}/something.md)",
                            },
                            "content": {
                                "type": "string",
                                "description": "The new knowledge to append",
                            },
                            "source_session_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The session IDs that provided this knowledge",
                            }
                        },
                        "required": ["path", "content", "source_session_ids"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "update_staging_memory",
                    "description": (
                        "Rewrite an existing staging file in-place. Use when a file has grown messy, "
                        "contains duplicates, or has outdated information that should be pruned. "
                        "Backs up the old version automatically."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": f"Relative path under memory directory (e.g. {self.configured_dirs[0]}/something.md)",
                            },
                            "content": {
                                "type": "string",
                                "description": "The full rewritten markdown content for the file",
                            },
                            "source_session_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The session IDs that provided this knowledge",
                            }
                        },
                        "required": ["path", "content", "source_session_ids"],
                    },
                },
            },
        ]

        try:
            tool_calls = await self._call_with_tools(
                prompt, tools,
                enable_thinking=True,
                temperature=self.dreamer_temperature,
            )

            for tc in tool_calls:
                try:
                    name = tc["name"]
                    args = tc["args"]

                    # Track source sessions
                    source_session_ids = args.get("source_session_ids", [])
                    for sid in source_session_ids:
                        for s_file in session_files:
                            if s_file.name == sid and s_file not in result.successful_sessions:
                                result.successful_sessions.append(s_file)

                    if name in ("update_user_profile", "append_user_profile"):
                        content = args.get("content", "")
                        is_update = name.startswith("update_")
                        target_file = self.user_file

                        if is_update and len(content.strip()) < 50:
                            self.logger.warning(
                                f"Rejected suspiciously short {name} operation (len: {len(content)})."
                            )
                            continue

                        target_file.parent.mkdir(parents=True, exist_ok=True)

                        if is_update:
                            target_file.write_text(content, encoding="utf-8")
                        else:
                            existing = (
                                target_file.read_text(encoding="utf-8") + "\n\n"
                                if target_file.exists()
                                else ""
                            )
                            target_file.write_text(existing + content.strip(), encoding="utf-8")
                        if target_file not in result.files_written:
                            result.files_written.append(target_file)

                    elif name == "append_staging_memory":
                        rel_path = args.get("path", "")
                        content = args.get("content", "")
                        if not content or not rel_path:
                            continue
                        is_valid_dir = any(rel_path.startswith(f"{d}/") for d in self.configured_dirs)
                        if not is_valid_dir:
                            continue
                        target = (self.memory_dir / rel_path).resolve()
                        if not target.is_relative_to(self.memory_dir.resolve()):
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True)

                        existing = (
                            target.read_text(encoding="utf-8") + "\n\n"
                            if target.exists()
                            else ""
                        )
                        target.write_text(existing + content.strip(), encoding="utf-8")
                        if target not in result.files_written:
                            result.files_written.append(target)

                    elif name == "update_staging_memory":
                        rel_path = args.get("path", "")
                        content = args.get("content", "")
                        if not content or not rel_path:
                            continue
                        is_valid_dir = any(rel_path.startswith(f"{d}/") for d in self.configured_dirs)
                        if not is_valid_dir:
                            continue
                        target = (self.memory_dir / rel_path).resolve()
                        if not target.is_relative_to(self.memory_dir.resolve()):
                            continue
                        # Safety: must be rewriting an EXISTING file, not creating new ones
                        if not target.exists():
                            self.logger.warning(f"update_staging_memory rejected: {rel_path} does not exist")
                            continue
                        # Reject suspiciously short rewrites (likely hallucinated)
                        if len(content.strip()) < 50:
                            self.logger.warning(f"Rejected short update_staging_memory for {rel_path}")
                            continue
                        # Backup before overwrite
                        shutil.copy2(target, target.with_suffix(".md.bak"))
                        target.write_text(content.strip(), encoding="utf-8")
                        if target not in result.files_written:
                            result.files_written.append(target)

                except Exception as ex:
                    self.logger.error(f"DREAM_TOOL_ERROR: {ex}")

            for s_file in session_files:
                if s_file not in result.successful_sessions:
                    result.empty_sessions.append(s_file)

        except Exception as e:
            self.logger.error(f"DREAM_ERROR: {e}")
            result.failed_sessions.extend(session_files)

        # ── Session state cleanup (owns session lifecycle flags) ──────────
        for session_dir in result.successful_sessions:
            try:
                scribe = MemoryScribe(self.workspace_root, session_dir.name)
                scribe.mark_session_dreamed()
            except Exception as ex:
                self.logger.error(f"DREAM_MARK_ERROR ({session_dir.name}): {ex}")

        for session_dir in itertools.chain(result.empty_sessions, result.failed_sessions):
            try:
                scribe = MemoryScribe(self.workspace_root, session_dir.name)
                scribe.increment_dream_retries()
            except Exception as ex:
                self.logger.error(f"DREAM_RETRY_ERROR ({session_dir.name}): {ex}")

        return result

    # ── Librarian pass ────────────────────────────────────────────────────────

    def get_promotion_candidates(self) -> list[Path]:
        """Return staging files whose line count meets or exceeds the promotion threshold."""
        candidates = []
        for staging_dir in self.staging_dirs:
            if not staging_dir.exists():
                continue
            for staging_file in staging_dir.rglob("*.md"):
                try:
                    with open(staging_file, "r", encoding="utf-8") as f:
                        chunk = list(itertools.islice(f, self.promotion_threshold))
                    if len(chunk) >= self.promotion_threshold:
                        candidates.append(staging_file)
                except OSError:
                    pass
        return candidates

    async def run_librarian(self, flagged: list[Path]) -> LibrarianResult:
        """Synthesise flagged staging files into permanent grimoire or skills artifacts in a batch."""
        result = LibrarianResult()
        librarian_prompt_file = self.prompts_dir / "librarian.md"
        if not librarian_prompt_file.exists() or not flagged:
            return result
        librarian_system = librarian_prompt_file.read_text(encoding="utf-8")

        batch_content = ""
        for staging_file in flagged:
            try:
                raw_content = staging_file.read_text(encoding="utf-8")
                batch_content += f"\n\n=== STAGING FILE: {staging_file.relative_to(self.memory_dir)} ===\n{raw_content}"
            except OSError:
                pass

        if not batch_content:
            return result

        # Read existing permanent artifacts so the Librarian can merge rather than duplicate
        existing_artifacts = ""
        for staging_dir in self.staging_dirs:
            if not staging_dir.exists():
                continue
            for artifact_file in staging_dir.glob("*.md"):
                # Skip staging files being promoted (they're in `flagged`)
                if artifact_file in flagged:
                    continue
                try:
                    content = artifact_file.read_text(encoding="utf-8")
                    if "promoted:" in content[:200]:  # Has frontmatter = is a permanent artifact
                        existing_artifacts += f"\n\n=== EXISTING ARTIFACT: {artifact_file.relative_to(self.memory_dir)} ===\n{content}"
                except OSError:
                    pass

        existing_section = (
            f"\n\n=== EXISTING PERMANENT ARTIFACTS (merge into these when topics overlap) ===\n{existing_artifacts}"
            if existing_artifacts
            else ""
        )

        prompt = (
            f"[SYSTEM: LIBRARIAN PROMPT]\n"
            f"You are the Citrine Librarian. Your job is to promote staging memories into permanent artifacts.\n\n"
            f"{batch_content}"
            f"{existing_section}\n\n"
            f"=== PROTOCOL & OUTPUT FORMAT ===\n"
            f"{librarian_system}\n\n"
            f"Synthesize the staging files above into clean, permanent knowledge documents.\n"
            f"Use `promote_memory_artifact` for new topics, or `merge_into_artifact` to update existing artifacts."
        )

        tools = [
            {
                "type": "function",
                "function": {
                    "name": "promote_memory_artifact",
                    "description": "Create a permanent domain, tools, or workflows artifact from synthesized staging knowledge.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "destination": {
                                "type": "string",
                                "enum": self.configured_dirs,
                                "description": "The category folder for this knowledge.",
                            },
                            "filename": {
                                "type": "string",
                                "description": "The target filename, e.g. ollama_integration.md",
                            },
                            "content": {
                                "type": "string",
                                "description": "The synthesized markdown content.",
                            },
                            "source_staging_files": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The relative paths of the staging files synthesized",
                            },
                        },
                        "required": ["destination", "filename", "content", "source_staging_files"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "merge_into_artifact",
                    "description": (
                        "Merge new knowledge into an EXISTING permanent artifact rather than creating a new file. "
                        "Use when the staging content covers the same topic as an existing artifact."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "Relative path to the existing artifact (e.g. domain/ollama_integration.md)",
                            },
                            "content": {
                                "type": "string",
                                "description": "The full merged/rewritten content for the artifact",
                            },
                            "source_staging_files": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The relative paths of the staging files synthesized",
                            },
                        },
                        "required": ["path", "content", "source_staging_files"],
                    },
                },
            },
        ]

        try:
            tool_calls = await self._call_with_tools(
                prompt, tools, temperature=self.dreamer_temperature
            )

            extracted_any = False
            for tc in tool_calls:
                try:
                    name = tc["name"]
                    args = tc["args"]

                    if name == "promote_memory_artifact":
                        destination = args.get("destination", "").lower()
                        filename = args.get("filename", "")
                        artifact_content = args.get("content", "")

                        if not destination or not filename or not artifact_content:
                            continue

                        target_dir = (
                            self.memory_dir / destination
                            if destination in self.configured_dirs
                            else self.memory_dir / "domain"
                        )
                        target_dir.mkdir(parents=True, exist_ok=True)
                        target_path = target_dir / filename

                        # Avoid overwriting existing artifacts
                        if target_path.exists():
                            stem = target_path.stem
                            suffix = target_path.suffix
                            target_path = target_dir / f"{stem}_v2{suffix}"

                        # Add frontmatter with provenance metadata
                        source_files = args.get("source_staging_files", [])
                        frontmatter = (
                            f"---\n"
                            f"promoted: {datetime.now().isoformat()}\n"
                            f"source_staging: {source_files}\n"
                            f"---\n\n"
                        )
                        target_path.write_text(frontmatter + artifact_content, encoding="utf-8")
                        extracted_any = True
                        if target_path not in result.created_artifacts:
                            result.created_artifacts.append(target_path)
                            
                        for sf in source_files:
                            path_obj = (self.memory_dir / sf).resolve()
                            if path_obj in flagged and path_obj not in result.promoted_files:
                                result.promoted_files.append(path_obj)

                    elif name == "merge_into_artifact":
                        rel_path = args.get("path", "")
                        merge_content = args.get("content", "")
                        if not rel_path or not merge_content:
                            continue
                        target = (self.memory_dir / rel_path).resolve()
                        if not target.is_relative_to(self.memory_dir.resolve()):
                            continue
                        if not target.exists():
                            self.logger.warning(f"merge_into_artifact: {rel_path} does not exist")
                            continue
                        # Backup before merge
                        shutil.copy2(target, target.with_suffix(".md.bak"))
                        # Add merge timestamp in frontmatter
                        merged = merge_content.strip()
                        if not merged.startswith("---"):
                            merged = f"---\nlast_merged: {datetime.now().isoformat()}\n---\n\n{merged}"
                        target.write_text(merged, encoding="utf-8")
                        extracted_any = True
                        if target not in result.created_artifacts:
                            result.created_artifacts.append(target)
                            
                        source_files = args.get("source_staging_files", [])
                        for sf in source_files:
                            path_obj = (self.memory_dir / sf).resolve()
                            if path_obj in flagged and path_obj not in result.promoted_files:
                                result.promoted_files.append(path_obj)

                except Exception as ex:
                    self.logger.error(f"LIBRARIAN_TOOL_ERROR: {ex}")

            if extracted_any:
                # Replace promoted staging files with pointer stubs
                for staging_file in result.promoted_files:
                    topic = staging_file.stem.replace("_", " ").title()
                    pointer = (
                        f"# {topic} Knowledge\n"
                        f"This domain has been promoted to a permanent artifact.\n"
                    )
                    try:
                        staging_file.write_text(pointer, encoding="utf-8")
                    except OSError:
                        pass

                # Commit the new semantic memories
                from src.tools.subprocess_utils import run_async_subprocess

                try:
                    await run_async_subprocess(["git", "add", "."], cwd=str(self.memory_dir))
                    await run_async_subprocess(
                        [
                            "git",
                            "commit",
                            "-m",
                            "DreamLoop: Consolidated staging memories to permanent domain artifacts",
                        ],
                        cwd=str(self.memory_dir),
                    )
                except Exception:
                    pass

        except Exception as e:
            self.logger.error(f"LIBRARIAN_BATCH_ERROR: {e}")

        return result
