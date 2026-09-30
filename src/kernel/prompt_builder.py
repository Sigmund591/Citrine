# Citrine v0.5.0
# src/kernel/prompt_builder.py
# Purpose: Assembles the master system prompt from .citrine/prompts/ files.
#

from pathlib import Path

import yaml

from src.core.paths import get_citrine_dir, get_memory_dir, get_prompts_dir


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
        "- You have used `final_answer` to output the final answer. Ensure your response is "
        "fully extracted from your internal thought process and delivered via this tool.\n"
        "- Claims about the state of this workspace require tool evidence.\n"
        "- You review the injected `MEMORY.md` before starting tasks to locate relevant context.\n"
        "- You respect the 15-tool soft limit by planning efficient tool batches "
        "(the `final_answer` tool is exempt from this budget).\n"
        "- **Retry Policy:** Retry failing commands twice with modified arguments, then change "
        "strategy. Ask for clarification only if the entire strategy space is exhausted. Make "
        "best-effort educated guesses for ambiguous configurations rather than asking endless "
        "questions.\n"
        "</success_criteria>\n\n"
        "<failure_conditions>\n"
        "You have FAILED the current instruction if you exhibit any of the following behaviors:\n"
        "- **Over-exploration:** You continue exploring files after the user's prompt is already "
        "satisfied.\n"
        "- **Context Bloat:** You fetch entire directories of files at once instead of reading "
        "specifically what you need.\n"
        "- **Text rendering abuse:** You use `run_python_snippet` or `run_bash_command` to render "
        "text to the user instead of responding directly.\n"
        "- **Plain text termination:** You deliver final responses or next steps as raw chat text "
        "instead of calling `final_answer`.\n"
        "- **Guessing File Contents:** You guess the contents of a file or directory without "
        "running a tool against the repo.\n"
        "- **Ignoring Rules:** You ignore the explicit constraints set in `AGENTS.md`.\n"
        "</failure_conditions>\n\n"
    )
    _DEFAULT_SUCCESS_CRITERIA_CHAT = (
        "<success_criteria>\n"
        "- Respond helpfully and directly to the user's message.\n"
        "- Use `final_answer` to deliver your answer.\n"
        "- Use `web_search` only when the user explicitly asks for web information.\n"
        "</success_criteria>\n\n"
    )

    def _read_config(self, path: Path) -> dict:
        try:
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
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

    def _read_optional(self, path: Path, tag_name: str | None = None) -> str:
        """Read a file, optionally wrapping its content in a <system_file> tag.
        Returns empty string on any I/O or encoding failure."""
        try:
            raw_content = path.read_text(encoding="utf-8")
            content = self._strip_frontmatter(raw_content)
            if tag_name:
                return f'<system_file name="{tag_name}">\n{content}\n</system_file>\n\n'
            return content + "\n\n"
        except (OSError, UnicodeDecodeError):
            return ""


    def build_master_index_prompt(
        self,
        workspace_root: Path,
        install_dir: Path,
        required_context: list[str] | None = None,
        session_id: str | None = None,
        active_mode: str = "agent",
        environment: dict | str | None = None,
    ) -> str:
        """Loads identity and auxiliary prompt files to build the Master Index."""
        global_prompts = get_prompts_dir(install_dir)
        global_memory = get_memory_dir(install_dir)
        local_citrine = get_citrine_dir(workspace_root)

        # 1. Identity (Primacy) — always loaded first.
        identity = self._read_optional(global_prompts / "identity.md")
        if session_id:
            identity = identity.replace("[session_id]", session_id)

        # 2. Stable Context (Cache-Aware) - Invariants and protocols
        if required_context is None:
            required_context = []

        system_parts = [identity]
        system_parts.extend(
            self._read_optional(global_prompts / file_name, tag_name=file_name)
            for file_name in required_context
        )

        config = self._read_config(global_prompts / "os_prompts_config.yaml")

        criteria_key = "success_criteria_chat" if active_mode == "chat" else "success_criteria"
        criteria_content = config.get(criteria_key)
        if criteria_content:
            criteria_content += "\n\n"
        else:
            criteria_content = (
                self._DEFAULT_SUCCESS_CRITERIA_CHAT
                if active_mode == "chat"
                else self._DEFAULT_SUCCESS_CRITERIA
            )
        system_parts.append(criteria_content)

        # 3. Volatile Context (Cache-Aware) - frequently changing state goes LAST
        if active_mode != "chat":
            system_parts.append(
                self._read_optional(local_citrine / "FILE_TREE.md", tag_name="FILE_TREE.md")
            )
        system_parts.append(
            self._read_optional(local_citrine / "memory" / "MEMORY.md", tag_name="MEMORY.md")
        )
        system_parts.append(
            self._read_optional(global_memory / "USER.md", tag_name="USER.md")
        )

        # Dynamic environment anchor (Time, Turn, State, Git, Tokens) at the very tail end
        env_content = ""
        if isinstance(environment, str):
            env_content = environment.strip()
        elif isinstance(environment, dict) and environment:
            env_content = yaml.dump(environment, default_flow_style=False, sort_keys=False).strip()
        elif session_id:
            # Backward compatibility fallback if legacy scratchpad.yaml exists on disk
            legacy_yaml = self._read_optional(
                local_citrine / "sessions" / session_id / "scratchpad.yaml"
            ).strip()
            if legacy_yaml:
                env_content = legacy_yaml

        if env_content:
            system_parts.append(f"\n\n<environment>\n{env_content}\n</environment>\n\n")

        if active_mode in ("chat", "plan"):
            mode_block = config.get(f"mode_{active_mode}", "").strip()
            if mode_block:
                system_parts.append("\n\n" + mode_block)

        return "".join(system_parts)
