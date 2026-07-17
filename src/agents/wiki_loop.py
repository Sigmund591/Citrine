# Citrine v0.2.0
# src/agents/wiki_loop.py
# Version: 2
# Purpose: Generates a workspace wiki from codebase analysis (not session logs).
#          Inherits shared scaffolding from BackgroundAgent.
#
# Owns:
#   - Scanning the repository (ASTs, markdown, file trees).
#   - Synthesizing global repository context into `workspace_overview.md`.
#
# Does NOT own:
#   - Reading conversational session logs (handled by DreamLoop).
#   - Daemon sleep and trigger orchestration (daemon.py).

import shutil
import time
from pathlib import Path

from src.agents.background_agent import BackgroundAgent
from src.core import config as citrine_config
from src.utils import llm_utils


class WorkspaceWikiLoop(BackgroundAgent):
    """Scans the workspace codebase and generates/updates a domain wiki file.

    Unlike DreamLoop (which processes session logs), this processes the
    actual source code to build an architectural understanding that future
    sessions can use for instant orientation.
    """

    _logger_name = "wiki_loop"

    def __init__(self, workspace_root: Path, install_dir: Path):
        super().__init__(workspace_root, install_dir)

        self.wiki_file = self.memory_dir / "domain" / "workspace_overview.md"
        self.max_source_chars = int(citrine_config.get("memory.wiki_max_source_chars", 15000))

    def _read_file_tree(self) -> str:
        """Read the pre-generated FILE_TREE.md workspace map."""
        ft = self.workspace_root / ".citrine" / "FILE_TREE.md"
        if ft.exists():
            try:
                return ft.read_text(encoding="utf-8")
            except OSError:
                return ""
        return ""

    async def _get_recent_changes(self) -> str:
        """Get recently changed files via git log."""
        try:
            from src.tools.subprocess_utils import run_async_subprocess

            returncode, stdout, _ = await run_async_subprocess(
                ["git", "log", "--oneline", "--name-only", "-20"],
                cwd=str(self.workspace_root),
                timeout=10,
            )
            return llm_utils.truncate_head(stdout, 3000, suffix="") if returncode == 0 else ""
        except Exception:
            return ""

    def _sample_key_files(self) -> str:
        """Read entry points, READMEs, and config files for context."""
        candidates = [
            "README.md", "AGENTS.md", "main.py", "setup.py", "pyproject.toml",
            "Makefile", "Dockerfile", "docker-compose.yml",
        ]
        content = ""
        remaining_chars = self.max_source_chars
        for name in candidates:
            if remaining_chars <= 0:
                break
            fp = self.workspace_root / name
            if fp.exists():
                try:
                    text = fp.read_text(encoding="utf-8")
                    text = llm_utils.truncate_head(text, 2000, suffix="\n... (truncated)")
                    content += f"\n\n=== {name} ===\n{text}"
                    remaining_chars -= len(text)
                except OSError:
                    pass
        return content

    def _read_existing_wiki(self) -> str:
        """Read the existing wiki for incremental updates."""
        if self.wiki_file.exists():
            try:
                return self.wiki_file.read_text(encoding="utf-8")
            except OSError:
                return ""
        return ""

    async def run(self) -> None:
        """Execute the workspace wiki generation/update pass."""
        file_tree = self._read_file_tree()
        if not file_tree:
            self.logger.info("No FILE_TREE.md found, skipping wiki generation")
            return  # No workspace scanned yet

        start = time.monotonic()

        recent_changes = await self._get_recent_changes()
        key_files = self._sample_key_files()
        existing_wiki = self._read_existing_wiki()

        # Load the wiki prompt template
        wiki_prompt_file = self.prompts_dir / "wiki.md"
        wiki_system = ""
        if wiki_prompt_file.exists():
            try:
                wiki_system = wiki_prompt_file.read_text(encoding="utf-8")
            except OSError:
                pass

        if not wiki_system:
            wiki_system = (
                "Synthesize the workspace information into a concise architectural "
                "overview. Focus on: project purpose, key modules, entry points, "
                "tech stack, and patterns a developer or AI agent needs to orient quickly."
            )

        existing_section = (
            f"\n\n=== EXISTING WIKI (update incrementally, don't rebuild from scratch) ===\n{existing_wiki}"
            if existing_wiki
            else ""
        )

        prompt = (
            f"[SYSTEM: WORKSPACE WIKI GENERATION]\n"
            f"Generate a workspace overview wiki for an AI coding agent.\n\n"
            f"=== FILE TREE ===\n{file_tree}\n\n"
            f"=== RECENT GIT CHANGES ===\n{recent_changes}\n\n"
            f"=== KEY FILES ===\n{key_files}"
            f"{existing_section}\n\n"
            f"=== INSTRUCTIONS ===\n{wiki_system}\n\n"
        )

        tools = [
            {
                "type": "function",
                "function": {
                    "name": "write_workspace_wiki",
                    "description": "Write the workspace overview wiki document.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "content": {
                                "type": "string",
                                "description": "The full markdown content for the workspace overview",
                            }
                        },
                        "required": ["content"],
                    },
                },
            }
        ]

        try:
            tool_calls = await self._call_with_tools(
                prompt, tools, enable_thinking=True, temperature=0.5
            )

            if tool_calls:
                for tc in tool_calls:
                    try:
                        if tc["name"] != "write_workspace_wiki":
                            continue
                        content = tc["args"].get("content", "")

                        if len(content.strip()) < 100:
                            self.logger.warning(
                                f"Rejected suspiciously short wiki output (len: {len(content)})"
                            )
                            continue

                        # Backup existing wiki before overwrite
                        if self.wiki_file.exists():
                            shutil.copy2(self.wiki_file, self.wiki_file.with_suffix(".md.bak"))

                        self.wiki_file.parent.mkdir(parents=True, exist_ok=True)
                        self.wiki_file.write_text(content.strip(), encoding="utf-8")

                        elapsed = time.monotonic() - start
                        self.logger.info(
                            f"Wiki pass completed in {elapsed:.1f}s, wrote {len(content)} chars"
                        )

                        # Commit the wiki update to git
                        try:
                            from src.tools.subprocess_utils import run_async_subprocess

                            await run_async_subprocess(
                                ["git", "add", "."],
                                cwd=str(self.memory_dir),
                                timeout=10,
                            )
                            await run_async_subprocess(
                                [
                                    "git",
                                    "commit",
                                    "-m",
                                    "WikiLoop: Updated workspace overview",
                                ],
                                cwd=str(self.memory_dir),
                                timeout=10,
                            )
                        except Exception as e:
                            self.logger.error(f"Failed to git commit wiki update: {e}")

                        break  # Only process the first valid tool call
                    except Exception as ex:
                        self.logger.error(f"WIKI_TOOL_ERROR: {ex}")
            else:
                elapsed = time.monotonic() - start
                self.logger.info(f"Wiki pass completed in {elapsed:.1f}s with no output")

        except Exception as e:
            self.logger.error(f"WIKI_LOOP_ERROR: {e}")
