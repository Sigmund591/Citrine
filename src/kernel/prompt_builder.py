# Citrine v0.1.5
# src/kernel/prompt_builder.py
# Version: 1
# Purpose: Builds the master system index by layering identity, context, and protocol prompts.

import os
from pathlib import Path
from typing import Optional


class PromptBuilder:
    def __init__(self):
        self._file_cache: dict[str, tuple[float, str]] = {}

    def _strip_frontmatter(self, content: str) -> str:
        stripped = content.lstrip()
        if not stripped.startswith("---"):
            return content
        parts = stripped.split("---", 2)
        if len(parts) >= 3:
            return parts[2].lstrip()
        return content

    def _read_optional(self, path: Path, tag_name: Optional[str] = None) -> str:
        """Read a file, optionally wrapping its content in a <system_file> tag.
        Returns empty string on any I/O or encoding failure. Caches based on mtime."""
        try:
            mtime = os.path.getmtime(path)
            cache_key = str(path)
            cached = self._file_cache.get(cache_key)
            if cached and cached[0] == mtime:
                content = cached[1]
            else:
                raw_content = path.read_text(encoding="utf-8")
                content = self._strip_frontmatter(raw_content)
                self._file_cache[cache_key] = (mtime, content)

            if tag_name:
                return f'<system_file name="{tag_name}">\n{content}\n</system_file>\n\n'
            return content + "\n\n"
        except (OSError, UnicodeDecodeError):
            return ""

    def _build_available_skills_block(self, workspace_root: Path, install_dir: Path) -> str:
        skills_dir = install_dir / "skills"
        if not skills_dir.exists():
            return ""

        # Check AGENTS.md for a skills filter list
        allowed_skills = None
        agents_md = workspace_root / "AGENTS.md"
        if agents_md.exists():
            try:
                raw_content = agents_md.read_text(encoding="utf-8")
                stripped = raw_content.lstrip()
                if stripped.startswith("---"):
                    parts = stripped.split("---", 2)
                    if len(parts) >= 3:
                        import yaml
                        meta = yaml.safe_load(parts[1]) or {}
                        if "skills" in meta and isinstance(meta["skills"], list):
                            allowed_skills = {str(s).strip().lower() for s in meta["skills"]}
            except Exception:
                pass

        category_descriptions = {}
        for desc_md in skills_dir.glob("**/DESCRIPTION.md"):
            try:
                content = desc_md.read_text(encoding="utf-8")
                stripped = content.lstrip()
                if stripped.startswith("---"):
                    parts = stripped.split("---", 2)
                    if len(parts) >= 3:
                        import yaml
                        meta = yaml.safe_load(parts[1]) or {}
                        cat_desc = meta.get("description")
                        if cat_desc:
                            rel = desc_md.relative_to(skills_dir)
                            cat = "/".join(rel.parts[:-1]) if len(rel.parts) > 1 else "general"
                            category_descriptions[cat] = str(cat_desc).strip()
            except Exception:
                continue

        skills_by_category = {}
        for skill_md in skills_dir.glob("**/SKILL.md"):
            try:
                rel_path = skill_md.relative_to(skills_dir)
                content = skill_md.read_text(encoding="utf-8")
                stripped = content.lstrip()
                meta = {}
                if stripped.startswith("---"):
                    parts = stripped.split("---", 2)
                    if len(parts) >= 3:
                        import yaml
                        meta = yaml.safe_load(parts[1]) or {}
                
                skill_folder_name = rel_path.parent.name
                name = str(meta.get("name") or skill_folder_name)
                
                # Filter out skills not present in the allowed list
                if allowed_skills is not None:
                    if name.lower() not in allowed_skills and skill_folder_name.lower() not in allowed_skills:
                        continue

                description = str(meta.get("description") or "")

                category_path = str(rel_path.parent.parent) if len(rel_path.parent.parts) > 1 else "general"
                category_path = category_path.replace("\\", "/")

                skills_by_category.setdefault(category_path, []).append((name, description))
            except Exception:
                continue

        if not skills_by_category:
            return ""

        index_lines = [
            "<available_skills>",
            "Review these available playbooks. If a task requires one, unlock it using `load_skill(skill_name)`. Do not guess skill names.\n"
        ]
        
        for category in sorted(skills_by_category.keys()):
            cat_desc = category_descriptions.get(category, "")
            tag_name = category.replace(" ", "-").replace("/", "-")
            
            if cat_desc:
                index_lines.append(f'<{tag_name} description="{cat_desc}">')
            else:
                index_lines.append(f'<{tag_name}>')

            for name, desc in sorted(skills_by_category[category], key=lambda x: x[0]):
                if desc:
                    index_lines.append(f"  - `{name}`: {desc}")
                else:
                    index_lines.append(f"  - `{name}`")
                    
            index_lines.append(f'</{tag_name}>')

        index_lines.append("</available_skills>\n\n")
        return "\n".join(index_lines)

    def build_master_index_prompt(
        self,
        workspace_root: Path,
        install_dir: Path,
        required_context: Optional[list[str]] = None,
        session_id: Optional[str] = None,
        active_mode: str = "agent",
    ) -> str:
        """Loads identity and auxiliary prompt files to build the Master Index."""
        global_prompts = install_dir / ".citrine" / "prompts"
        global_memory = install_dir / ".citrine" / "memory"
        local_citrine = workspace_root / ".citrine"

        # 1. Identity (Primacy) — always loaded first.
        system_content = self._read_optional(global_prompts / "identity.md")
        if session_id:
            system_content = system_content.replace("[session_id]", session_id)

        # 2. Stable Context (Cache-Aware) - Invariants and protocols
        # AGENTS.md contains workspace-specific agent architecture rules — not needed
        # in conversational mode where tool use and agentic behavior are disabled.
        if active_mode != "chat":
            system_content += self._read_optional(
                workspace_root / "AGENTS.md", tag_name="AGENTS.md"
            )
        
        if required_context is None:
            required_context = []

        for file_name in required_context:
            system_content += self._read_optional(
                global_prompts / file_name, tag_name=file_name
            )

        if active_mode != "chat":
            system_content += self._build_available_skills_block(workspace_root, install_dir)

        if active_mode == "chat":
            system_content += (
                "<success_criteria>\n"
                "- Respond helpfully and directly to the user's message.\n"
                "- Use `final_answer` to deliver your answer.\n"
                "- Use `research_op` only when the user explicitly asks for web information.\n"
                "</success_criteria>\n\n"
            )
        else:
            system_content += (
                """<success_criteria>
- The user's prompt is fully satisfied.
- You have used `final_answer` to output the final answer. Plain text also ends the turn, but `final_answer` is the reliable terminal — never leave your answer inside a <think> block.
- Claims about the state of this workspace require tool evidence.
- You consult `MEMORY.md` before starting tasks to locate relevant context.
- You respect the 15-tool soft limit by planning efficient tool batches.
- **Retry Policy:** Retry failing commands twice with modified arguments, then change strategy. Ask for clarification only if the entire strategy space is exhausted. Make best-effort educated guesses for ambiguous configurations rather than asking endless questions.
</success_criteria>

<failure_conditions>
You have FAILED the current instruction if you exhibit any of the following behaviors:
- **Over-exploration:** You continue exploring files after the user's prompt is already satisfied.
- **Context Bloat:** You fetch entire directories of files at once instead of reading specifically what you need.
- **Text rendering abuse:** You use `run_python_snippet` or `run_bash_command` to render text to the user instead of responding directly.
- **Guessing File Contents:** You guess the contents of a file or directory without running a tool against the repo.
- **Ignoring Rules:** You ignore the explicit constraints set in `AGENTS.md`.
</failure_conditions>

"""
            )

        # 3. Volatile Context (Cache-Aware) - frequently changing state goes LAST
        if active_mode != "chat":
            system_content += self._read_optional(
                local_citrine / "FILE_TREE.md", tag_name="FILE_TREE.md"
            )
        system_content += self._read_optional(
            local_citrine / "memory" / "MEMORY.md", tag_name="MEMORY.md"
        )
        system_content += self._read_optional(
            global_memory / "USER.md", tag_name="USER.md"
        )

        
        if session_id and active_mode != "chat":
            scratchpad_content = self._read_optional(
                local_citrine / "sessions" / session_id / "scratchpad.md"
            ).strip()
            if scratchpad_content:
                system_content += f"<active_scratchpad>\n{scratchpad_content}\n</active_scratchpad>\n\n"

        return system_content
