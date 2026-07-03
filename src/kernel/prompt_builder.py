# Citrine v0.1.0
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
            """<stop_rules>

- **Stop when complete**: Once you have fully satisfied the user's prompt, stop exploring files and return your answer using the `final_response` tool. Do not output text directly, you must use the tool.
- **Do not read tests blindly**: Unless the user explicitly asks you to fix or run tests, do not proactively open files in `tests/`.
- **Fail fast**: If a tool call or command fails twice in a row, stop attempting to fix it blindly and ask the user for clarification.
- **Scope limitation**: Limit file exploration strictly to the `src/` directory unless instructed otherwise.
- **Answer directly**: Make your best guess if a configuration file is ambiguous instead of asking an endless string of clarifying questions.
- **No print-scripts**: NEVER use `run_python_snippet` or `run_bash_command` just to `print()` or `echo` text. If your script's only purpose is to output pre-written text (essays, explanations, formatted responses), use `final_response` directly instead. `run_python_snippet` is for computation, data processing, and file operations — not as a text rendering engine.
</stop_rules>

"""
        )

        import datetime
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        system_content += f"<system_time>\nThe current local time is: {now}\n</system_time>\n\n"

        return system_content
