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

    def build_master_index_prompt(
        self,
        workspace_root: Path,
        install_dir: Path,
        required_context: Optional[list[str]] = None,
        session_id: Optional[str] = None,
    ) -> str:
        """Loads identity and auxiliary prompt files to build the Master Index."""
        global_prompts = install_dir / ".citrine" / "prompts"
        global_memory = install_dir / ".citrine" / "memory"
        local_citrine = workspace_root / ".citrine"

        # 1. Identity (Primacy) — always loaded first.
        system_content = self._read_optional(global_prompts / "identity.md")
        if session_id:
            system_content = system_content.replace("[session_id]", session_id)

        # 2. Context (Body) — inject dynamic memories early.
        system_content += self._read_optional(
            local_citrine / "FILE_TREE.md", tag_name="FILE_TREE.md"
        )
        system_content += self._read_optional(
            local_citrine / "memory" / "MEMORY.md", tag_name="MEMORY.md"
        )
        system_content += self._read_optional(
            global_memory / "USER.md", tag_name="USER.md"
        )
        system_content += self._read_optional(
            workspace_root / "AGENTS.md", tag_name="AGENTS.md"
        )
        if session_id:
            scratchpad_content = self._read_optional(
                local_citrine / "sessions" / session_id / "scratchpad.md"
            ).strip()
            if scratchpad_content:
                system_content += f"<active_scratchpad>\n{scratchpad_content}\n</active_scratchpad>\n\n"

        # 3. Protocol & Format (Recency)
        if required_context is None:
            required_context = []

        for file_name in required_context:
            system_content += self._read_optional(
                global_prompts / file_name, tag_name=file_name
            )

        system_content += (
            """<success_criteria>
- The user's prompt is fully satisfied.
- You have used `final_response` to output the final answer.
- File exploration is strictly confined to implementation files (e.g., `src/`).
- You have made best-effort assumptions for ambiguous configurations to provide an immediate solution.
</success_criteria>

<failure_conditions>
You have FAILED the current instruction if you exhibit any of the following behaviors:
- **Over-exploration:** You continue exploring files after the user's prompt is already satisfied.
- **Testing without permission:** You read or execute test files without the user's explicit request.
- **Blind looping:** You attempt a failing command or tool call more than twice in a row without halting to ask for clarification.
- **Text rendering abuse:** You use `run_python_snippet` or `run_bash_command` to render text to the user instead of exclusively using `final_response`.
- **Endless clarification:** You ask endless clarifying questions about ambiguous config files instead of making a direct, educated guess.
</failure_conditions>

"""
        )

        return system_content
