# Citrine v0.3.0
# src/tools/builtin/file_ops.py
# Purpose: Built-in tools for file system operations.

import asyncio
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field

from src.core import config as citrine_config
from src.tools.subprocess_utils import run_async_subprocess
from src.tools.tool_executor import get_executor, toolbox
from src.utils import llm_utils

INJECTED_PROMPT_FILES = {
    "identity.md",
    "FILE_TREE.md",
    "MEMORY.md",
    "USER.md",
    "workspace.yaml",
}


def _is_system_prompt(path: str | Path) -> bool:
    """Check if the given path targets a file already injected into the context."""
    return Path(path).name in INJECTED_PROMPT_FILES


# Read-only workspace rules and internal metadata:
# The agent may read AGENTS.md for explicit rule discovery and inspect .git for repository
# state, but must NEVER overwrite project operating constraints or tamper with git metadata.
READ_ONLY_FILES = {"AGENTS.md"}
READ_ONLY_DIRS = {".git", ".venv", "venv", ".github"}

READ_ONLY_ERROR = (
    "[SYSTEM NOTICE] <error>This path is read-only. Modifying project rules (AGENTS.md), "
    "git repository internals (.git), virtual environments (.venv), CI workflows (.github), "
    "or system prompts (.citrine/prompts) is prohibited.</error>"
)


def _is_read_only(path: str | Path) -> bool:
    """True for files or directories the agent can read but not modify."""
    p = Path(path)
    if p.name in READ_ONLY_FILES:
        return True
    parts = p.parts
    if any(part in READ_ONLY_DIRS for part in parts):
        return True
    if ".citrine" in parts and "prompts" in parts:
        return True
    return False


async def _maybe_commit_memory(resolved_path: Path, action: str):
    """If the operation modified files in .citrine/memory/, rebuild MEMORY.md and optionally
    commit.

    Rebuilding MEMORY.md ensures live index updates without requiring an application restart.
    Git commit is opt-in via `memory.git_versioning: true` in config.yaml.
    """
    try:
        memory_dir = get_executor().workspace_root / ".citrine" / "memory"
        if not resolved_path.is_relative_to(memory_dir):
            return

        parts = resolved_path.relative_to(memory_dir).parts
        if "sessions" in parts or "turns" in parts:
            return

        # Avoid recursive rebuild if the modified file is MEMORY.md itself
        if resolved_path.name == "MEMORY.md":
            return

        # 1. Rebuild MEMORY.md index immediately so changes reflect in real time
        from src.memory.memory_scribe import MemoryScribe
        staging_dirs = citrine_config.get("memory.staging_dirs", ["domain", "tools"])
        await asyncio.to_thread(MemoryScribe.rebuild_memory_index, memory_dir, staging_dirs)

        # 2. Atomic commit if git versioning is enabled
        if citrine_config.get("memory.git_versioning", False):
            await run_async_subprocess(["git", "add", "."], cwd=str(memory_dir))
            rel_name = resolved_path.relative_to(memory_dir)
            await run_async_subprocess(
                ["git", "commit", "-m", f"Auto-memory: {action} {rel_name}"],
                cwd=str(memory_dir),
            )
    except Exception:
        pass


@toolbox.tool(
    name="read_file",
    description="Read the contents of a file. Supports optional line numbering ranges.",
)
async def read_file(
    path: Annotated[str, Field(description="Workspace-relative file path to read.")],
    start_line: Annotated[
        int | None,
        Field(description="Optional 1-indexed line number to start reading from."),
    ] = None,
    end_line: Annotated[
        int | None,
        Field(
            description="Optional 1-indexed line number to stop reading at (inclusive)."
        ),
    ] = None,
) -> str:
    def _blocking_io():
        if _is_system_prompt(path):
            return (
                "[SYSTEM NOTICE] <error>File content is already injected into the system prompt. "
                "Redundant read aborted.</error>"
            )
        try:
            resolved = get_executor().resolve_file(path)
            if _is_system_prompt(resolved):
                return (
                    "[SYSTEM NOTICE] <error>File content is already injected into the system prompt. "
                    "Redundant read aborted.</error>"
                )
        except (FileNotFoundError, ValueError) as e:
            return str(e)
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines(keepends=True)

            s_idx = max(0, start_line - 1) if start_line is not None else 0
            e_idx = end_line if end_line is not None else len(lines)

            sliced_lines = lines[s_idx:e_idx]
            if not sliced_lines:
                return (
                    f"[ERROR] File contains {len(lines)} lines, but requested range "
                    f"{start_line}-{end_line} is invalid or empty."
                )

            # Prepend line numbers so the model can orient itself
            numbered_lines = []
            for i, line in enumerate(sliced_lines):
                # Using 4 spaces for line number padding
                numbered_lines.append(f"{s_idx + i + 1:4d} | {line}")

            header = (
                f"--- {path} (Lines {s_idx + 1}-{s_idx + len(sliced_lines)} "
                f"of {len(lines)}) ---\n"
            )

            # Budget constraints — the 45/45 middle-slice is centralized in
            # llm_utils.truncate_lines_middle so read_file doesn't reimplement
            # it. Reserve the header's own chars from the budget passed in.
            budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))
            body = llm_utils.truncate_lines_middle(
                numbered_lines,
                max(0, budget_chars - len(header)),
                start_line=s_idx + 1,
                path=path,
            )

            return header + body
        except OSError as e:
            return f"[ERROR] Could not read file: {e}"

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="write_file",
    description="Write full content to a file. Creates parent directories if they don't exist.",
)
async def write_file(
    path: Annotated[str, Field(description="Workspace-relative file path to write.")],
    content: Annotated[str, Field(description="Content to write to the file.")],
) -> str:
    if _is_system_prompt(path):
        return (
            "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
            "by the framework. Manual edits aborted.</error>"
        )
    if _is_read_only(path):
        return READ_ONLY_ERROR
    try:
        resolved = get_executor().resolve_for_write(path)
        if _is_system_prompt(resolved):
            return (
                "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
                "by the framework. Manual edits aborted.</error>"
            )
        if _is_read_only(resolved):
            return READ_ONLY_ERROR
        is_new = not resolved.exists()

        def _blocking_io():
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")

        await asyncio.to_thread(_blocking_io)
        await _maybe_commit_memory(resolved, "write")
        if is_new:
            return f"[SYSTEM SUCCESS: NEW FILE {path}]\n\n{content}"
        return f"[SYSTEM SUCCESS] Successfully wrote to {path}"
    except Exception as e:
        return f"[ERROR] Could not write file: {e}"


IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".import_linter_cache",
    "node_modules",
    "sessions",
    "logs",
    ".sys_backup",
}


class EditOperation(BaseModel):
    old_str: str = Field(
        description=(
            "The exact existing text to find (must match uniquely, including "
            "whitespace and indentation)."
        )
    )
    new_str: str = Field(
        description="The replacement text (use empty string to delete)."
    )


@toolbox.tool(
    name="multi_edit",
    description=(
        "Apply multiple exact search-and-replace edits to a single file atomically. "
        "All edits are validated before any writes occur."
    ),
)
async def multi_edit(
    path: Annotated[
        str,
        Field(description="Workspace-relative path to the target file to edit."),
    ],
    edits: Annotated[
        list[EditOperation],
        Field(description="List of search/replace edits to apply atomically in order."),
    ],
) -> str:
    if not edits:
        return "[ERROR] 'edits' list must not be empty."
    if _is_system_prompt(path):
        return (
            "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
            "by the framework. Manual edits aborted.</error>"
        )
    if _is_read_only(path):
        return READ_ONLY_ERROR

    try:
        resolved = get_executor().resolve_file(path)
        get_executor().resolve_for_write(path)
        if _is_system_prompt(resolved):
            return (
                "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
                "by the framework. Manual edits aborted.</error>"
            )
        if _is_read_only(resolved):
            return READ_ONLY_ERROR
    except (FileNotFoundError, ValueError) as e:
        return str(e)

    def _blocking_multi_edit():
        try:
            original_content = resolved.read_text(encoding="utf-8")
        except OSError as e:
            return None, f"[ERROR] Could not read {path}: {e}"

        current_content = original_content

        # Pass 1: Validation and simulation
        for i, edit_op in enumerate(edits, start=1):
            if isinstance(edit_op, dict):
                old_str = edit_op.get("old_str")
                new_str = edit_op.get("new_str")
            else:
                old_str = getattr(edit_op, "old_str", None)
                new_str = getattr(edit_op, "new_str", None)

            if old_str is None:
                return None, f"[ERROR] Edit #{i} is missing 'old_str'. No edits were applied."
            if new_str is None:
                return None, f"[ERROR] Edit #{i} is missing 'new_str'. No edits were applied."
            if not old_str:
                return (
                    None,
                    f"[ERROR] Edit #{i}: 'old_str' cannot be empty. No edits were applied.",
                )

            if old_str not in current_content:
                return (
                    None,
                    f"[ERROR] Edit #{i} failed: Could not find `old_str` in {path}. "
                    "Exact match failed — ensure spacing, indentation, and line breaks match "
                    f"perfectly. No edits were applied.\nRequested old_str:\n{old_str}\n",
                )

            count = current_content.count(old_str)
            if count > 1:
                return (
                    None,
                    f"[ERROR] Edit #{i} failed: Ambiguous match. `old_str` appears {count} times "
                    f"in {path}. Include more surrounding context to make the match unique. "
                    "No edits were applied.",
                )

            current_content = current_content.replace(old_str, new_str, 1)

        # Pass 2: Write to disk
        try:
            resolved.write_text(current_content, encoding="utf-8")
        except OSError as e:
            return None, f"[ERROR] Could not write to {path}: {e}"

        import difflib
        old_lines = original_content.splitlines(keepends=True)
        new_lines = current_content.splitlines(keepends=True)
        diff_lines = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile=f"a/{path}", tofile=f"b/{path}",
            n=3,
        ))
        diff_text = "".join(diff_lines).rstrip()
        return diff_text, None

    diff_text, err = await asyncio.to_thread(_blocking_multi_edit)
    if err:
        return err
    await _maybe_commit_memory(resolved, "multi_edit")
    return f"[SYSTEM SUCCESS] Applied {len(edits)} edit(s) to {path}\n\n```diff\n{diff_text}\n```"


def preview_file_operation(tool_name: str, args: dict) -> tuple[str | None, str | None]:
    """Compute an in-memory unified diff preview for write_file or multi_edit without touching
    disk.

    Returns (diff_text, error_message).
    If simulation succeeds: returns (diff_text, None).
    If simulation fails: returns (None, error_message).
    """
    path = args.get("path")
    if not path:
        return None, "[ERROR] Missing 'path' parameter."

    if _is_system_prompt(path):
        return (
            None,
            "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is "
            "managed by the framework. Manual edits aborted.</error>",
        )
    if _is_read_only(path):
        return None, READ_ONLY_ERROR

    try:
        executor = get_executor()
    except Exception as e:
        return None, f"[ERROR] Workspace executor not available: {e}"

    import difflib

    if tool_name == "write_file":
        new_content = args.get("content", "")
        try:
            resolved = executor.resolve_for_write(path)
            if _is_system_prompt(resolved):
                return (
                    None,
                    "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is "
                    "managed by the framework. Manual edits aborted.</error>",
                )
            if _is_read_only(resolved):
                return None, READ_ONLY_ERROR
        except Exception as e:
            return None, str(e)

        original_content = ""
        if resolved.exists():
            try:
                original_content = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                return None, f"[ERROR] Could not read {path}: {e}"

        old_lines = original_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)
        diff_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                n=3,
            )
        )
        diff_text = "".join(diff_lines).rstrip()
        return (diff_text if diff_text else "(No changes)"), None

    elif tool_name == "multi_edit":
        edits = args.get("edits", [])
        if not edits:
            return None, "[ERROR] 'edits' list must not be empty."

        try:
            resolved = executor.resolve_file(path)
            executor.resolve_for_write(path)
            if _is_system_prompt(resolved):
                return (
                    None,
                    "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is "
                    "managed by the framework. Manual edits aborted.</error>",
                )
            if _is_read_only(resolved):
                return None, READ_ONLY_ERROR
        except Exception as e:
            return None, str(e)

        try:
            original_content = resolved.read_text(encoding="utf-8")
        except OSError as e:
            return None, f"[ERROR] Could not read {path}: {e}"

        current_content = original_content
        for i, edit_op in enumerate(edits, start=1):
            if isinstance(edit_op, dict):
                old_str = edit_op.get("old_str")
                new_str = edit_op.get("new_str")
            else:
                old_str = getattr(edit_op, "old_str", None)
                new_str = getattr(edit_op, "new_str", None)

            if old_str is None:
                return None, f"[ERROR] Edit #{i} is missing 'old_str'. No edits were applied."
            if new_str is None:
                return None, f"[ERROR] Edit #{i} is missing 'new_str'. No edits were applied."
            if not old_str:
                return (
                    None,
                    f"[ERROR] Edit #{i}: 'old_str' cannot be empty. No edits were applied.",
                )

            if old_str not in current_content:
                return (
                    None,
                    f"[ERROR] Edit #{i} failed: Could not find `old_str` in {path}. "
                    "Exact match failed — ensure spacing, indentation, and line breaks match "
                    f"perfectly. No edits were applied.\nRequested old_str:\n{old_str}\n",
                )

            count = current_content.count(old_str)
            if count > 1:
                return (
                    None,
                    f"[ERROR] Edit #{i} failed: Ambiguous match. `old_str` appears {count} times "
                    f"in {path}. Include more surrounding context to make the match unique. "
                    "No edits were applied.",
                )

            current_content = current_content.replace(old_str, new_str, 1)

        old_lines = original_content.splitlines(keepends=True)
        new_lines = current_content.splitlines(keepends=True)
        diff_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                n=3,
            )
        )
        diff_text = "".join(diff_lines).rstrip()
        return (diff_text if diff_text else "(No changes)"), None

    return None, f"[ERROR] Unsupported preview tool: {tool_name}"


@toolbox.tool(
    name="grep",
    description=(
        "Search file contents for a pattern (string or regex). Returns matches with line "
        "numbers and surrounding context lines."
    ),
)
async def grep(
    pattern: Annotated[
        str,
        Field(description="Search pattern (substring or regular expression)."),
    ],
    path: Annotated[
        str,
        Field(
            description="Workspace-relative file or directory path to search in (default: '.')."
        ),
    ] = ".",
    context_lines: Annotated[
        int,
        Field(description="Number of context lines before and after each match (default: 2)."),
    ] = 2,
    is_regex: Annotated[
        bool,
        Field(description="Treat pattern as a regular expression (default: False)."),
    ] = False,
) -> str:
    if not pattern:
        return "[ERROR] 'pattern' is required for grep."

    def _blocking_grep():
        try:
            workspace_root = get_executor().workspace_root
            search_target = path if path else "."
            try:
                resolved = get_executor().resolve_file(search_target)
            except FileNotFoundError:
                resolved = (workspace_root / search_target).resolve()

            if not resolved.exists():
                return f"[ERROR] Search target path does not exist: {path}"

            # Direct search of .citrine/sessions or .citrine/logs is blocked to prevent context
            # token flooding
            citrine_dir = workspace_root / ".citrine"
            sessions_dir = (citrine_dir / "sessions").resolve()
            logs_dir = (citrine_dir / "logs").resolve()

            is_blocked = False
            try:
                if (
                    resolved == sessions_dir
                    or resolved.is_relative_to(sessions_dir)
                    or resolved == logs_dir
                    or resolved.is_relative_to(logs_dir)
                ):
                    is_blocked = True
            except AttributeError:
                if (
                    resolved == sessions_dir
                    or sessions_dir in resolved.parents
                    or resolved == logs_dir
                    or logs_dir in resolved.parents
                ):
                    is_blocked = True

            if is_blocked:
                return (
                    "[ERROR] Direct filesystem search of .citrine/sessions or .citrine/logs is "
                    "blocked to prevent context token flooding. Use the 'session-recall' skill "
                    "(load_skill('session-recall') -> search_past_sessions, list_past_sessions, "
                    "read_past_session) for historical session retrieval."
                )

            import os
            import re

            compiled_regex = None
            lower_query = None
            if is_regex:
                try:
                    compiled_regex = re.compile(pattern, re.MULTILINE)
                except re.error as e:
                    return f"[ERROR] Invalid regular expression '{pattern}': {e}"
            else:
                lower_query = pattern.lower()

            ctx = max(0, min(context_lines, 20))
            budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))

            ignored_extensions = {
                ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip",
                ".tar", ".gz", ".pyc", ".db", ".sqlite", ".bin", ".gguf", ".lock",
            }

            # Gather target files
            target_files: list[Path] = []
            if resolved.is_file():
                target_files.append(resolved)
            else:
                for root, dirs, files in os.walk(resolved):
                    dirs[:] = [
                        d for d in dirs
                        if d not in IGNORED_DIRECTORIES and not d.startswith(".")
                    ]
                    for fname in files:
                        fpath = Path(root) / fname
                        if fpath.suffix.lower() not in ignored_extensions:
                            target_files.append(fpath)

            file_matches: list[str] = []
            total_match_count = 0

            for fpath in target_files:
                try:
                    rel_p = fpath.relative_to(workspace_root)
                except ValueError:
                    rel_p = fpath

                try:
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue

                # Fast pre-filter: skip line splitting if the query does not occur in the file
                if compiled_regex is not None:
                    if not compiled_regex.search(text):
                        continue
                elif lower_query is not None:
                    if lower_query not in text.lower():
                        continue

                lines = text.splitlines()
                matching_indices = []
                for idx, line in enumerate(lines):
                    matched = False
                    if compiled_regex is not None:
                        if compiled_regex.search(line):
                            matched = True
                    elif lower_query is not None:
                        if lower_query in line.lower():
                            matched = True
                    if matched:
                        matching_indices.append(idx)

                if not matching_indices:
                    continue

                total_match_count += len(matching_indices)

                # Group adjacent/overlapping context ranges
                ranges: list[tuple[int, int]] = []
                for idx in matching_indices:
                    start = max(0, idx - ctx)
                    end = min(len(lines) - 1, idx + ctx)
                    if ranges and start <= ranges[-1][1] + 1:
                        ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
                    else:
                        ranges.append((start, end))

                # Build snippet for this file
                match_set = set(matching_indices)
                file_blocks: list[str] = [f"--- {rel_p} ---"]
                for r_start, r_end in ranges:
                    for l_idx in range(r_start, r_end + 1):
                        marker = ">" if l_idx in match_set else " "
                        file_blocks.append(f"{marker} {l_idx + 1:4d} | {lines[l_idx]}")
                    file_blocks.append("  ...")

                if file_blocks[-1] == "  ...":
                    file_blocks.pop()

                file_matches.append("\n".join(file_blocks))

            header = (
                f"=== Grep Results for '{pattern}' in '{path}' "
                f"({total_match_count} matches) ===\n\n"
            )
            if not file_matches:
                return f"{header}No matches found."

            output = header + "\n\n".join(file_matches)
            if len(output) > budget_chars:
                # Not llm_utils.truncate_lines_middle: that's a head+tail
                # middle-slice over individual lines, which is the right
                # model for one continuous file but would splice unrelated
                # matches from different files together here. Grep results
                # are independent per-file blocks, so this keeps whole
                # leading blocks (like `head`) instead.
                kept_blocks = []
                curr_len = len(header)
                for block in file_matches:
                    if curr_len + len(block) + 2 > budget_chars - 300:
                        break
                    kept_blocks.append(block)
                    curr_len += len(block) + 2

                stub = (
                    f"\n\n... [TRUNCATED: Showing {len(kept_blocks)} of {len(file_matches)} "
                    f"matching files ({total_match_count} total matches). Narrow your search path "
                    "or query.] ..."
                )
                return header + "\n\n".join(kept_blocks) + stub

            return output
        except Exception as e:
            return f"[ERROR] Grep failed: {e}"

    return await asyncio.to_thread(_blocking_grep)
