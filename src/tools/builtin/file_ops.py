# Citrine
# src/tools/builtin/file_ops.py
# Purpose: Built-in tools for filesystem operations and Single Source of Truth for diff simulation.
#          `file_ops` (`apply_edits_to_content()`, `generate_unified_diff()`) unifies simulation
#          across HITL previews and disk writes.

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, Field

from src.core import config as citrine_config
from src.memory.memory_scribe import MemoryScribe
from src.tools.registry import toolbox
from src.tools.workspace_context import get_executor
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
from src.core.paths import (
    CITRINE_SUBDIR,
    IGNORED_PARTS,
    PROTECTED_READ_ONLY_DIRS,
    get_logs_dir,
    get_sessions_dir,
)

READ_ONLY_FILES = {"AGENTS.md"}
READ_ONLY_DIRS = set(PROTECTED_READ_ONLY_DIRS)

READ_ONLY_ERROR = (
    "[SYSTEM NOTICE] <error>This path is read-only. Modifying project rules (AGENTS.md), "
    "git repository internals (.git), virtual environments (.venv), CI workflows (.github), "
    "or system prompts (.citrine/prompts) is prohibited.</error>"
)


def _workspace_relative_parts(path: str | Path) -> tuple[str, ...]:
    """Return path components relative to workspace_root when `path` lies inside it."""
    p = Path(path)
    if p.is_absolute():
        try:
            ws_res = get_executor().workspace_root.resolve()
        except Exception:
            ws_res = None
        if ws_res is not None:
            for candidate in (p, p.resolve()):
                if candidate.is_relative_to(ws_res):
                    return candidate.relative_to(ws_res).parts
    return p.parts


def _is_read_only(path: str | Path) -> bool:
    """True for files or directories the agent can read but not modify."""
    p = Path(path)
    if p.name in READ_ONLY_FILES:
        return True
    parts = _workspace_relative_parts(p)
    if any(part in READ_ONLY_DIRS for part in parts):
        return True
    if any(
        parts[i] == CITRINE_SUBDIR and parts[i + 1] == "prompts"
        for i in range(len(parts) - 1)
    ):
        return True
    return False


def check_path_protection(path: str | Path, resolved: Path | None = None) -> str | None:
    """Validate path against system prompt and read-only protections for write/edit operations.

    Returns error string if blocked, None if permitted.
    """
    if _is_system_prompt(path):
        return (
            "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
            "by the framework. Manual edits aborted.</error>"
        )
    if _is_read_only(path):
        return READ_ONLY_ERROR

    if resolved is not None:
        if _is_system_prompt(resolved):
            return (
                "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed "
                "by the framework. Manual edits aborted.</error>"
            )
        if _is_read_only(resolved):
            return READ_ONLY_ERROR

    return None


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
            if not lines and (start_line is None or start_line <= 1) and end_line is None:
                return f"--- {path} (Empty file, 0 lines) ---\n"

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
    name="write_file",
    description=(
        "Write full content to a file, or perform an exact substring replacement if `target` is provided. "
        "Creates parent directories if they don't exist."
    ),
)
async def write_file(
    path: Annotated[str, Field(description="Workspace-relative file path to write or edit.")],
    content: Annotated[
        str,
        Field(
            description=(
                "Content to write to the file, or replacement text if `target` is provided."
            )
        ),
    ] = "",
    target: Annotated[
        str | None,
        Field(
            description=(
                "Optional exact existing text to replace. If omitted, writes or creates the entire file."
            )
        ),
    ] = None,
    old_str: Annotated[
        str | None,
        Field(description="Alias for target."),
    ] = None,
    edits: Annotated[
        list[EditOperation] | None,
        Field(
            description="Optional list of search/replace edits (for multi-replacement)."
        ),
    ] = None,
) -> str:
    guard_err = check_path_protection(path)
    if guard_err:
        return guard_err

    try:
        executor = get_executor()
        search_target = target if target is not None else old_str

        # In-place edit mode (target/old_str or edits list)
        if search_target is not None or edits is not None:
            if edits is not None and not edits:
                return "[ERROR] 'edits' list must not be empty."

            resolved = executor.resolve_file(path)
            executor.resolve_for_write(str(resolved))
            guard_err = check_path_protection(path, resolved)
            if guard_err:
                return guard_err

            def _blocking_edit():
                try:
                    original_content = resolved.read_text(encoding="utf-8")
                except OSError as e:
                    return None, f"[ERROR] Could not read {path}: {e}"

                edit_list = (
                    edits
                    if edits
                    else [{"old_str": search_target, "new_str": content}]
                )
                new_content, err = apply_edits_to_content(
                    original_content, edit_list, path
                )
                if err or new_content is None:
                    return None, err

                try:
                    resolved.write_text(new_content, encoding="utf-8")
                except OSError as e:
                    return None, f"[ERROR] Could not write to {path}: {e}"

                diff_text = generate_unified_diff(
                    original_content, new_content, path
                )
                return diff_text, None

            diff_text, err = await asyncio.to_thread(_blocking_edit)
            if err:
                return err

            if hasattr(executor, "workspace_root"):
                await MemoryScribe.sync_memory_file(
                    executor.workspace_root, resolved, "write"
                )
            if edits:
                return (
                    f"[SYSTEM SUCCESS] Applied {len(edits)} edit(s) to {path}\n\n```diff\n{diff_text}\n```"
                )
            return (
                f"[SYSTEM SUCCESS] Applied edit to {path}\n\n```diff\n{diff_text}\n```"
            )

        # Full file write / creation mode
        resolved = executor.resolve_for_write(path)
        guard_err = check_path_protection(path, resolved)
        if guard_err:
            return guard_err
        is_new = not resolved.exists()

        def _blocking_write():
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")

        await asyncio.to_thread(_blocking_write)
        if hasattr(executor, "workspace_root"):
            await MemoryScribe.sync_memory_file(
                executor.workspace_root, resolved, "write"
            )
        if is_new:
            return f"[SYSTEM SUCCESS: NEW FILE {path}]\n\n{content}"
        return f"[SYSTEM SUCCESS] Successfully wrote to {path}"
    except Exception as e:
        return f"[ERROR] Could not write file: {e}"


IGNORED_DIRECTORIES = set(IGNORED_PARTS) | {"sessions", "logs"}


def generate_unified_diff(
    original_content: str,
    new_content: str,
    path_display: str,
    context_lines: int = 3,
) -> str:
    """Generate a standard unified diff between original and new file content."""
    import difflib

    old_lines = original_content.splitlines(keepends=True)
    new_lines = new_content.splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path_display}",
            tofile=f"b/{path_display}",
            n=context_lines,
        )
    )
    return "".join(
        line if line.endswith("\n") else f"{line}\n"
        for line in diff_lines
    ).rstrip("\n")


def apply_edits_to_content(
    content: str,
    edits: Sequence[EditOperation | dict[str, Any]],
    path_display: str = "",
) -> tuple[str | None, str | None]:
    """Simulate applying a sequence of search-and-replace edits to string content.

    Returns (new_content, None) on success, or (None, error_message) on failure.
    """
    current_content = content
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
            target_desc = f" in {path_display}" if path_display else ""
            return (
                None,
                f"[ERROR] Edit #{i} failed: Could not find `old_str`{target_desc}. "
                "Exact match failed — ensure spacing, indentation, and line breaks match "
                f"perfectly. No edits were applied.\nRequested old_str:\n{old_str}\n",
            )

        count = current_content.count(old_str)
        if count > 1:
            target_desc = f" in {path_display}" if path_display else ""
            return (
                None,
                f"[ERROR] Edit #{i} failed: Ambiguous match. `old_str` appears {count} times"
                f"{target_desc}. Include more surrounding context to make the match unique. "
                "No edits were applied.",
            )

        current_content = current_content.replace(old_str, new_str, 1)

    return current_content, None


def preview_file_operation(tool_name: str, args: dict) -> tuple[str | None, str | None]:
    """Compute an in-memory unified diff preview for write_file without touching
    disk.

    Returns (diff_text, error_message).
    If simulation succeeds: returns (diff_text, None).
    If simulation fails: returns (None, error_message).
    """
    path = args.get("path")
    if not path:
        return None, "[ERROR] Missing 'path' parameter."

    guard_err = check_path_protection(path)
    if guard_err:
        return None, guard_err

    try:
        executor = get_executor()
    except Exception as e:
        return None, f"[ERROR] Workspace executor not available: {e}"

    if tool_name == "write_file":
        raw_target = args.get("target")
        target = raw_target if raw_target is not None else args.get("old_str")
        edits = args.get("edits")

        # Edit simulation mode
        if target is not None or edits is not None:
            if edits is not None and not edits:
                return None, "[ERROR] 'edits' list must not be empty."

            try:
                resolved = executor.resolve_file(path)
                executor.resolve_for_write(str(resolved))
                guard_err = check_path_protection(path, resolved)
                if guard_err:
                    return None, guard_err
                original_content = resolved.read_text(encoding="utf-8", errors="replace")
            except Exception as e:
                return None, str(e)

            edit_list = (
                edits
                if edits
                else [{"old_str": target, "new_str": args.get("content", "")}]
            )
            new_content, err = apply_edits_to_content(original_content, edit_list, path)
            if err or new_content is None:
                return None, err
            diff_text = generate_unified_diff(original_content, new_content, path)
            return (diff_text if diff_text else "(No changes)"), None

        # Full write simulation mode
        new_content = args.get("content", "")
        try:
            resolved = executor.resolve_for_write(path)
            guard_err = check_path_protection(path, resolved)
            if guard_err:
                return None, guard_err
        except Exception as e:
            return None, str(e)

        original_content = ""
        if resolved.exists():
            try:
                original_content = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                return None, f"[ERROR] Could not read {path}: {e}"

        diff_text = generate_unified_diff(original_content, new_content, path)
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
            executor = get_executor()
            workspace_root = executor.workspace_root
            ws_resolved = workspace_root.resolve()
            search_target = path if path else "."
            try:
                resolved = executor.resolve_file(search_target)
            except FileNotFoundError:
                candidate = (
                    executor._resolve_path(search_target)
                    if hasattr(executor, "_resolve_path") and callable(executor._resolve_path)
                    else None
                )
                resolved = (
                    candidate
                    if isinstance(candidate, Path)
                    else (workspace_root / search_target).resolve()
                )

            if not resolved.is_relative_to(ws_resolved):
                return f"[ERROR] Path traversal denied: '{path}' resolves outside workspace root."

            if not resolved.exists():
                return f"[ERROR] Search target path does not exist: {path}"

            # Direct search of .citrine/sessions or .citrine/logs is blocked to prevent context
            # token flooding
            sessions_dir = get_sessions_dir(workspace_root).resolve()
            logs_dir = get_logs_dir(workspace_root).resolve()

            def _is_blocked_path(target_p: Path) -> bool:
                try:
                    return (
                        target_p == sessions_dir
                        or target_p.is_relative_to(sessions_dir)
                        or target_p == logs_dir
                        or target_p.is_relative_to(logs_dir)
                    )
                except AttributeError:
                    return (
                        target_p == sessions_dir
                        or sessions_dir in target_p.parents
                        or target_p == logs_dir
                        or logs_dir in target_p.parents
                    )

            if _is_blocked_path(resolved):
                return (
                    "[ERROR] Direct filesystem search of .citrine/sessions or .citrine/logs is "
                    "blocked to prevent context token flooding. Use the 'session-recall' skill "
                    "(load_skill('session-recall') -> search_past_sessions, list_past_sessions, "
                    "read_past_session) for historical session retrieval."
                )

            if resolved.is_file() and (_is_system_prompt(search_target) or _is_system_prompt(resolved)):
                return (
                    "[SYSTEM NOTICE] <error>File content is already injected into the system prompt. "
                    "Redundant search aborted.</error>"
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
                    root_path = Path(root)
                    safe_dirs: list[str] = []
                    for d in dirs:
                        if d in IGNORED_DIRECTORIES or d.startswith("."):
                            continue
                        try:
                            resolved_dir = (root_path / d).resolve()
                        except OSError:
                            continue
                        if resolved_dir.is_relative_to(ws_resolved) and not _is_blocked_path(resolved_dir):
                            safe_dirs.append(d)
                    dirs[:] = safe_dirs
                    for fname in files:
                        fpath = root_path / fname
                        if fpath.suffix.lower() in ignored_extensions:
                            continue
                        try:
                            resolved_fpath = fpath.resolve()
                        except OSError:
                            continue
                        if (
                            not resolved_fpath.is_file()
                            or not resolved_fpath.is_relative_to(ws_resolved)
                            or _is_blocked_path(resolved_fpath)
                            or _is_system_prompt(fpath)
                            or _is_system_prompt(resolved_fpath)
                        ):
                            continue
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
