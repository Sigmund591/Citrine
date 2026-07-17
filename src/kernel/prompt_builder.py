# Citrine v0.2.0
# src/kernel/prompt_builder.py
# Version: 2
# Purpose: Assembles the master system prompt from .citrine/prompts/ files.
#
# Owns:
#   - Loading and caching prompt files (identity, AGENTS.md, success criteria,
#     mode blocks, scratchpad notice, FILE_TREE, MEMORY, USER.md).
#   - YAML frontmatter stripping from loaded files.
#   - Hardcoded fallback constants (_DEFAULT_SUCCESS_CRITERIA*) used ONLY
#     when the corresponding .md file is missing.
#   - Active scratchpad content injection (reads live scratchpad.md).
#   - [session_id] placeholder replacement in loaded templates.
#
# Does NOT own:
#   - Prompt text authoring — edit .citrine/prompts/*.md files, not Python.
#   - Semantic memory injection (turn_bootstrap.py appends RAG results).
#   - Context budget / trimming (session_log.py → history.py).
#   - Agent behavioral policy enforcement (the model follows the prompts).

import os
from pathlib import Path
from typing import Optional, Any
import yaml

class PromptBuilder:
    # Terminal-contract safety net (see tests/kernel/test_terminal_contract.py
    # and AGENTS.md "Terminal Contracts & Think Channels"): the final_answer
    # instruction MUST reach the model even if an operator's
    # `.citrine/prompts/success_criteria*.md` is missing or misconfigured.
    # These mirror the default `.citrine/prompts/success_criteria*.md` files
    # and are used ONLY as a fallback when those files can't be read — editing
    # the files still overrides this without a code change.
    _DEFAULT_SUCCESS_CRITERIA = (
        "<success_criteria>\n"
        "- The user's prompt is fully satisfied.\n"
        "- You have used `final_answer` to output the final answer. Ensure your response is fully extracted from your internal thought process and delivered via this tool.\n"
        "- Claims about the state of this workspace require tool evidence.\n"
        "- You review the injected `MEMORY.md` before starting tasks to locate relevant context.\n"
        "- You respect the 15-tool soft limit by planning efficient tool batches.\n"
        "- **Retry Policy:** Retry failing commands twice with modified arguments, then change strategy. Ask for clarification only if the entire strategy space is exhausted. Make best-effort educated guesses for ambiguous configurations rather than asking endless questions.\n"
        "</success_criteria>\n\n"
        "<failure_conditions>\n"
        "You have FAILED the current instruction if you exhibit any of the following behaviors:\n"
        "- **Over-exploration:** You continue exploring files after the user's prompt is already satisfied.\n"
        "- **Context Bloat:** You fetch entire directories of files at once instead of reading specifically what you need.\n"
        "- **Text rendering abuse:** You use `run_python_snippet` or `run_bash_command` to render text to the user instead of responding directly.\n"
        "- **Guessing File Contents:** You guess the contents of a file or directory without running a tool against the repo.\n"
        "- **Ignoring Rules:** You ignore the explicit constraints set in `AGENTS.md`.\n"
        "</failure_conditions>\n\n"
    )
    _DEFAULT_SUCCESS_CRITERIA_CHAT = (
        "<success_criteria>\n"
        "- Respond helpfully and directly to the user's message.\n"
        "- Use `final_answer` to deliver your answer.\n"
        "- Use `research_op` only when the user explicitly asks for web information.\n"
        "</success_criteria>\n\n"
    )

    def __init__(self):
        self._file_cache: dict[str, tuple[float, Any]] = {}

    def _read_config(self, path: Path) -> dict:
        """Reads a yaml config file, caching the parsed dictionary."""
        try:
            mtime = os.path.getmtime(path)
            cache_key = str(path) + "_yaml"
            cached = self._file_cache.get(cache_key)
            if cached and cached[0] == mtime:
                return cached[1]
            
            content = path.read_text(encoding="utf-8")
            parsed = yaml.safe_load(content) or {}
            self._file_cache[cache_key] = (mtime, parsed)
            return parsed
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            return {}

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

        config = self._read_config(global_prompts / "os_prompts_config.yaml")

        criteria_key = "success_criteria_chat" if active_mode == "chat" else "success_criteria"
        criteria_content = config.get(criteria_key)
        if criteria_content:
            criteria_content += "\n\n"
        else:
            criteria_content = (
                self._DEFAULT_SUCCESS_CRITERIA_CHAT if active_mode == "chat" else self._DEFAULT_SUCCESS_CRITERIA
            )
        system_content += criteria_content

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

            scratchpad_notice = config.get("scratchpad_notice", "").strip()
            if scratchpad_notice:
                system_content += "\n\n" + scratchpad_notice.replace("[session_id]", session_id)

        if active_mode in ("chat", "plan"):
            mode_block = config.get(f"mode_{active_mode}", "").strip()
            if mode_block:
                system_content += "\n\n" + mode_block

        return system_content
