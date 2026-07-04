# Citrine v0.1.5
# src/agents/dream_loop.py
# Version: 1
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.

import itertools
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest


class DreamLoop:
    def __init__(self, workspace_root: Path, install_dir: Path):
        self.workspace_root = workspace_root
        self.install_dir = install_dir
        self.memory_dir = self.workspace_root / ".citrine" / "memory"
        self.index_file = self.memory_dir / "MEMORY.md"
        self.user_file = self.install_dir / ".citrine" / "memory" / "USER.md"
        self.prompts_dir = self.install_dir / ".citrine" / "prompts"
        self.kernel = KernelAdapter()
        self.model = self.kernel.config["citrine_model"]
        self.max_output_tokens = self.kernel.config.get("max_output_tokens", 8192)
        self.dreamer_temperature = self.kernel.config.get("dreamer_temperature", 0.7)
        mem_cfg = self.kernel.config.get("memory", {})
        self.promotion_threshold = int(mem_cfg.get("promotion_threshold", 100))

        self.configured_dirs = mem_cfg.get("staging_dirs", ["domain", "tools"])
        self.staging_dirs = [self.memory_dir / d for d in self.configured_dirs]

        self.logger = logging.getLogger("dream_loop")
        self.logger.setLevel(logging.INFO)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            self.memory_dir / "dream_telemetry.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=1,
        )
        self.logger.addHandler(handler)

    async def run(self, session_files: list[Path]):
        if not session_files:
            return

        # Step 1: Orient (Read the Index & User Profile)
        index_content = ""
        if self.index_file.exists():
            with open(self.index_file, "r", encoding="utf-8") as f:
                index_content = f.read()

        user_content = ""
        if self.user_file.exists():
            with open(self.user_file, "r", encoding="utf-8") as f:
                user_content = f.read()

        # Step 1b: Read existing staging files so the LLM can merge rather than duplicate
        staging_content = ""
        for staging_dir in self.staging_dirs:
            if staging_dir.exists():
                for staging_file in sorted(staging_dir.glob("*.md")):
                    try:
                        rel = staging_file.relative_to(self.memory_dir)
                        with open(staging_file, "r", encoding="utf-8") as f:
                            content = f.read()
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
        dream_system = ""
        if dream_prompt_file.exists():
            dream_system = dream_prompt_file.read_text(encoding="utf-8")
        else:
            dream_system = "You are performing a dream - a reflective pass over your memory files. Synthesize what you've learned recently into durable, well-organized memories so that future sessions can orient quickly."

        dream_system += "\nPrefer appending new observations to USER.md using the append_user_profile tool rather than completely overwriting it."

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
                            }
                        },
                        "required": ["content"],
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
                            }
                        },
                        "required": ["content"],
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
                        },
                        "required": ["path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "update_staging_memory",
                    "description": "Rewrite an existing staging file in-place. Use when a file has grown messy, contains duplicates, or has outdated information that should be pruned. Backs up the old version automatically.",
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
                        },
                        "required": ["path", "content"],
                    },
                },
            },
        ]

        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.model,
            max_output_tokens=self.max_output_tokens,
            context_window=self.kernel.config.get("context_window", 8192),
            enable_thinking=True,  # Allow the Dreamer to reason through the consolidation
            temperature=self.dreamer_temperature,
            tools=tools,
        )

        try:
            response = await self.kernel.generate(request)

            produced_output = False
            if hasattr(response, "tool_calls") and response.tool_calls:
                import json

                for tc in response.tool_calls:
                    try:
                        name = tc.get("function", {}).get("name")
                        args_raw = tc.get("function", {}).get("arguments", "{}")
                        args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw

                        if name in ("update_user_profile", "append_user_profile"):
                            content = args.get("content", "")
                            is_update = name.startswith("update_")
                            target_file = self.user_file

                            if is_update and len(content.strip()) < 50:
                                self.logger.warning(
                                    f"Rejected suspiciously short {name} operation (len: {len(content)})."
                                )
                                continue

                            if target_file.exists():
                                import shutil

                                backup_path = target_file.with_suffix(".md.bak")
                                shutil.copy2(target_file, backup_path)

                            target_file.parent.mkdir(parents=True, exist_ok=True)

                            if is_update:
                                target_file.write_text(content, encoding="utf-8")
                            else:
                                existing = (
                                    target_file.read_text(encoding="utf-8") + "\n\n"
                                    if target_file.exists()
                                    else ""
                                )
                                target_file.write_text(
                                    existing + content.strip(), encoding="utf-8"
                                )
                            produced_output = True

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
                            target.write_text(
                                existing + content.strip(), encoding="utf-8"
                            )
                            produced_output = True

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
                            import shutil
                            shutil.copy2(target, target.with_suffix(".md.bak"))
                            target.write_text(content.strip(), encoding="utf-8")
                            produced_output = True

                    except Exception as ex:
                        self.logger.error(f"DREAM_TOOL_ERROR: {ex}")

            # Rebuild index via static method (no throwaway MemoryScribe needed)
            try:
                from src.memory.memory_scribe import MemoryScribe

                MemoryScribe.rebuild_memory_index(self.memory_dir, self.configured_dirs)
            except Exception as e:
                self.logger.error(f"Failed to rebuild MEMORY.md after dream: {e}")

            # Cleanup processed sessions
            for session_dir in session_files:
                try:
                    (session_dir / ".dreamed").touch()
                    raw_log = session_dir / "session_raw.log"
                    if raw_log.exists():
                        if produced_output:
                            raw_log.unlink()
                        else:
                            # Archive rather than destroy — dream produced no output
                            raw_log.rename(raw_log.with_suffix(".log.bak"))
                            self.logger.warning(
                                f"Dream produced no output for {session_dir.name}; raw log archived as .bak"
                            )
                except OSError:
                    pass

        except Exception as e:
            # Silently handle errors since this runs in the background
            self.logger.error(f"DREAM_ERROR: {e}")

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

    async def run_librarian(self, flagged: list[Path]):
        """Synthesize flagged staging files into permanent grimoire or skills artifacts in a batch."""
        librarian_prompt_file = self.prompts_dir / "librarian.md"
        if not librarian_prompt_file.exists() or not flagged:
            return
        librarian_system = librarian_prompt_file.read_text(encoding="utf-8")

        batch_content = ""
        for staging_file in flagged:
            try:
                raw_content = staging_file.read_text(encoding="utf-8")
                batch_content += f"\n\n=== STAGING FILE: {staging_file.relative_to(self.memory_dir)} ===\n{raw_content}"
            except OSError:
                pass

        if not batch_content:
            return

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
            if existing_artifacts else ""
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
                        },
                        "required": ["destination", "filename", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "merge_into_artifact",
                    "description": "Merge new knowledge into an EXISTING permanent artifact rather than creating a new file. Use when the staging content covers the same topic as an existing artifact.",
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
                        },
                        "required": ["path", "content"],
                    },
                },
            },
        ]

        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.model,
            max_output_tokens=self.max_output_tokens,
            context_window=self.kernel.config.get("context_window", 8192),
            temperature=self.dreamer_temperature,
        )

        try:
            request.tools = tools
            response = await self.kernel.generate(request)

            extracted_any = False
            if hasattr(response, "tool_calls") and response.tool_calls:
                import json

                for tc in response.tool_calls:
                    try:
                        name = tc.get("function", {}).get("name")
                        args_raw = tc.get("function", {}).get("arguments", "{}")
                        args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw

                        if name == "promote_memory_artifact":
                            destination = args.get("destination", "").lower()
                            filename = args.get("filename", "")
                            artifact_content = args.get("content", "")

                            if not destination or not filename or not artifact_content:
                                continue

                            if destination in self.configured_dirs:
                                target_dir = self.memory_dir / destination
                            else:
                                target_dir = self.memory_dir / "domain"

                            target_dir.mkdir(parents=True, exist_ok=True)
                            target_path = target_dir / filename

                            # Avoid overwriting existing artifacts
                            if target_path.exists():
                                stem = target_path.stem
                                suffix = target_path.suffix
                                target_path = target_dir / f"{stem}_v2{suffix}"

                            # Add frontmatter with provenance metadata
                            from datetime import datetime
                            frontmatter = (
                                f"---\n"
                                f"promoted: {datetime.now().isoformat()}\n"
                                f"source_staging: {[str(sf.relative_to(self.memory_dir)) for sf in flagged]}\n"
                                f"---\n\n"
                            )
                            target_path.write_text(frontmatter + artifact_content, encoding="utf-8")
                            extracted_any = True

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
                            import shutil
                            shutil.copy2(target, target.with_suffix(".md.bak"))
                            # Add merge timestamp in frontmatter
                            from datetime import datetime
                            merged = merge_content.strip()
                            if not merged.startswith("---"):
                                merged = f"---\nlast_merged: {datetime.now().isoformat()}\n---\n\n{merged}"
                            target.write_text(merged, encoding="utf-8")
                            extracted_any = True
                    except Exception as ex:
                        self.logger.error(f"LIBRARIAN_TOOL_ERROR: {ex}")

            # Replace all flagged staging files with pointers if we extracted artifacts
            if extracted_any:
                for staging_file in flagged:
                    topic = staging_file.stem
                    pointer = (
                        f"# {topic.replace('_', ' ').title()} Knowledge\n"
                        f"This domain has been promoted to a permanent artifact.\n"
                    )
                    try:
                        staging_file.write_text(pointer, encoding="utf-8")
                    except OSError:
                        pass

                # Commit the new semantic memories
                from src.tools.subprocess_utils import run_async_subprocess

                try:
                    # Rebuild the semantic router before committing
                    try:
                        from src.memory.memory_scribe import MemoryScribe

                        MemoryScribe.rebuild_memory_index(self.memory_dir, self.configured_dirs)
                    except Exception as ex:
                        self.logger.error(
                            f"Failed to rebuild index after librarian: {ex}"
                        )

                    await run_async_subprocess(
                        ["git", "add", "."], cwd=str(self.memory_dir)
                    )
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
