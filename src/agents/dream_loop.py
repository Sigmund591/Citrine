# Citrine v0.0.5
# src/agents/dream_loop.py
# Version: 1
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.

import re
import itertools
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from src.kernel.kernel_adapter import KernelAdapter
from src.core.schemas import KernelRequest
from src.core import llm_utils

class DreamLoop:
    def __init__(self, workspace_root: Path):
        self.workspace_root = workspace_root
        self.memory_dir = self.workspace_root / ".citrine" / "memory"
        self.staging_dirs = [
            self.memory_dir / "tools", 
            self.memory_dir / "domain",
            self.memory_dir / "workflows" 
        ]
        self.index_file = self.memory_dir / "INDEX.md"
        self.user_file = self.memory_dir / "USER.md"
        self.prompts_dir = self.workspace_root / "config" / "prompts"
        self.kernel = KernelAdapter()
        self.model = self.kernel.config["model_synthesizer"]
        mem_cfg = self.kernel.config.get("memory", {})
        self.promotion_threshold = int(mem_cfg.get("promotion_threshold", 100))
        
        self.logger = logging.getLogger("dream_loop")
        self.logger.setLevel(logging.INFO)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(self.memory_dir / "dream_telemetry.log", maxBytes=5*1024*1024, backupCount=1)
        self.logger.addHandler(handler)
        

    async def run(self, turn_files: list[Path]):
        if not turn_files:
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
                
        # Step 2: Consolidate (Read the Scribe Logs)
        turns_content = ""
        for file in turn_files:
            try:
                header_name = file.parent.name if file.name == "turn.md" else file.name
                turns_content += f"\n\n--- {header_name} ---\n"
                turns_content += file.read_text(encoding="utf-8")
            except Exception:
                pass
                
        # Step 3: Prune & Update (The LLM Call)
        dream_prompt_file = self.prompts_dir / "dream.md"
        dream_system = ""
        if dream_prompt_file.exists():
            dream_system = dream_prompt_file.read_text(encoding="utf-8")
        else:
            dream_system = "You are performing a dream - a reflective pass over your memory files. Synthesize what you've learned recently into durable, well-organized memories so that future sessions can orient quickly."
            
        staging_section = f"\n\n=== EXISTING STAGING FILES ===\n{staging_content}" if staging_content else ""

        prompt = (
            f"[SYSTEM: MASTER PROMPT]\n"
            f"You are performing a dream - a reflective, asynchronous pass over your recent turn memory files.\n\n"
            f"=== CURRENT INDEX.MD ===\n{index_content}\n\n"
            f"=== CURRENT USER.MD ===\n{user_content}"
            f"{staging_section}\n\n"
            f"=== RECENT TURN LOGS ===\n{turns_content}\n\n"
            f"=== PROTOCOL & OUTPUT FORMAT ===\n{dream_system}\n\n"
        )
        
        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.model,
            max_output_tokens=8192,
            context_window=self.kernel.config.get("context_window", 8192),
            enable_thinking=True, # Allow the Dreamer to reason through the consolidation
            temperature=0.7,
        )
        
        try:
            # Generate markdown directly
            response = await self.kernel.generate(request)
            raw_text = response.text or ""
            
            # Log the raw text for debugging
            self.logger.info(f"DREAM_RUN: {raw_text}")
                
            # Extract clean text from <think> tags if present
            _, clean_text = llm_utils.extract_thinking(raw_text)

            # Parse <index_update>
            index_content_match = llm_utils.extract_xml_tag(clean_text, "index_update")
            if index_content_match:
                new_index = llm_utils.strip_markdown_wrappers(index_content_match)
                if new_index:
                    self.index_file.write_text(new_index, encoding="utf-8")
                    
            # Parse <user_update>
            user_content_match = llm_utils.extract_xml_tag(clean_text, "user_update")
            if user_content_match:
                new_user = llm_utils.strip_markdown_wrappers(user_content_match)
                if new_user:
                    self.user_file.write_text(new_user, encoding="utf-8")

            # Parse <memory_file path="..."> staging file blocks
            for rel_path, content in llm_utils.extract_xml_tags_with_attr(clean_text, "memory_file", "path"):
                if not content:
                    continue
                # Restrict writes to tools/, domain/, and workflows/ subdirs only (security boundary)
                if not (rel_path.startswith("tools/") or rel_path.startswith("domain/") or rel_path.startswith("workflows/")):
                    continue
                target = (self.memory_dir / rel_path).resolve()
                # Guard against path traversal — resolved target must stay inside memory_dir
                if not target.is_relative_to(self.memory_dir.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content.strip(), encoding="utf-8")
            
            # Cleanup processed turns
            for file in turn_files:
                try:
                    file.unlink()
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

        prompt = (
            f"[SYSTEM: LIBRARIAN PROMPT]\n"
            f"You are the Citrine Librarian. Your job is to promote multiple staging memories into permanent artifacts.\n\n"
            f"{batch_content}\n\n"
            f"=== PROTOCOL & OUTPUT FORMAT ===\n"
            f"{librarian_system}\n\n"
            f"Synthesize the staging files above into clean, permanent knowledge documents.\n"
            f"For EACH staging file (or logical group), output a <destination> and an <artifact filename=\"...\">...</artifact> tag."
        )

        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.model,
            max_output_tokens=8192,
            context_window=self.kernel.config.get("context_window", 8192),
            temperature=0.7,
        )

        try:
            response = await self.kernel.generate(request)
            raw_text = response.text or ""

            self.logger.info(f"LIBRARIAN_BATCH_RUN: {raw_text}")

            _, clean_text = llm_utils.extract_thinking(raw_text)

            extracted_any = False
            blocks = re.split(r"(?=<destination>)", clean_text)
            for block in blocks:
                destination = llm_utils.extract_xml_tag(block, "destination")
                artifacts = llm_utils.extract_xml_tags_with_attr(block, "artifact", "filename")

                if not destination or not artifacts:
                    continue

                destination = destination.lower()
                for filename, artifact_content in artifacts:
                    if destination == "tools":
                        target_dir = self.memory_dir / "tools"
                    else:
                        target_dir = self.memory_dir / "domain"

                    target_dir.mkdir(parents=True, exist_ok=True)
                    target_path = target_dir / filename

                    # Avoid overwriting existing domain artifacts
                    if target_path.exists():
                        stem = target_path.stem
                        suffix = target_path.suffix
                        target_path = target_dir / f"{stem}_v2{suffix}"

                    target_path.write_text(artifact_content, encoding="utf-8")
                    extracted_any = True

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
                import subprocess
                try:
                    subprocess.run(["git", "add", "."], cwd=str(self.memory_dir), capture_output=True)
                    subprocess.run(["git", "commit", "-m", "DreamLoop: Consolidated staging memories to permanent domain artifacts"], cwd=str(self.memory_dir), capture_output=True)
                except Exception:
                    pass

        except Exception as e:
            self.logger.error(f"LIBRARIAN_BATCH_ERROR: {e}")
