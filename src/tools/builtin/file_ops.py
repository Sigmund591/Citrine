# Citrine v0.2.0
# src/tools/builtin/file_ops.py
# Purpose: Built-in tools for file system operations.

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated, Literal
import asyncio
from src.tools.subprocess_utils import run_async_subprocess
from pathlib import Path
from src.core import config as citrine_config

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


# Read-only workspace rules: the agent may read AGENTS.md (for explicit
# rule discovery) but must never rewrite its own operating constraints.
READ_ONLY_FILES = {"AGENTS.md"}


def _is_read_only(path: str | Path) -> bool:
    """True for files the agent can read but not modify."""
    return Path(path).name in READ_ONLY_FILES


async def _maybe_commit_memory(resolved_path: Path, action: str):
    """If the operation modified the memory repository, create an atomic commit.

    Disabled by default. Opt in via `memory.git_versioning: true` in config.yaml.
    """
    # Short-circuit if git versioning is disabled (default: off).
    # Prevents silent subprocess failures when .citrine/memory isn't a git repo.
    if not citrine_config.get("memory.git_versioning", False):
        return

    try:
        memory_dir = get_executor().workspace_root / ".citrine" / "memory"
        if not resolved_path.is_relative_to(memory_dir):
            return

        parts = resolved_path.relative_to(memory_dir).parts
        if "sessions" in parts or "turns" in parts:
            return

        await run_async_subprocess(["git", "add", "."], cwd=str(memory_dir))
        rel_name = resolved_path.relative_to(memory_dir)
        await run_async_subprocess(
            ["git", "commit", "-m", f"Auto-memory: {action} {rel_name}"],
            cwd=str(memory_dir),
        )
    except Exception:
        pass


async def _read_file(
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
            return "[SYSTEM NOTICE] <error>File content is already injected into the system prompt. Redundant read aborted.</error>"
        try:
            resolved = get_executor().resolve_file(path)
        except FileNotFoundError as e:
            return str(e)
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines(keepends=True)

            s_idx = max(0, start_line - 1) if start_line is not None else 0
            e_idx = end_line if end_line is not None else len(lines)

            sliced_lines = lines[s_idx:e_idx]
            if not sliced_lines:
                return f"[ERROR] File contains {len(lines)} lines, but requested range {start_line}-{end_line} is invalid or empty."

            # Prepend line numbers so the model can orient itself
            numbered_lines = []
            for i, line in enumerate(sliced_lines):
                # Using 4 spaces for line number padding
                numbered_lines.append(f"{s_idx + i + 1:4d} | {line}")

            header = f"--- {path} (Lines {s_idx + 1}-{s_idx + len(sliced_lines)} of {len(lines)}) ---\n"
            
            # 1. Calculate budget constraints
            budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))
            total_chars = len(header) + sum(len(line) for line in numbered_lines)
            
            # 2. If it fits, return the whole thing
            if total_chars <= budget_chars:
                return header + "".join(numbered_lines)
                
            # 3. If it doesn't fit, calculate how many lines we can afford
            # Allocate roughly 45% of budget to top, 45% to bottom, leaving 10% for the stub
            half_budget = int(budget_chars * 0.45)
            
            top_lines = []
            top_chars = len(header)
            for line in numbered_lines:
                if top_chars + len(line) > half_budget:
                    break
                top_lines.append(line)
                top_chars += len(line)
                
            bottom_lines = []
            bottom_chars = 0
            for line in reversed(numbered_lines):
                if bottom_chars + len(line) > half_budget:
                    break
                bottom_lines.insert(0, line)
                bottom_chars += len(line)
                
            # 4. Construct the final output
            hidden_start = s_idx + len(top_lines) + 1
            hidden_end = s_idx + len(sliced_lines) - len(bottom_lines)
            
            stub = (
                f"\n... [TRUNCATED: Lines {hidden_start} to {hidden_end} hidden "
                f"to save context space. To read the middle, call file_system_op "
                f"with action='read', start_line={hidden_start}, end_line={hidden_end}] ...\n\n"
            )
            
            return header + "".join(top_lines) + stub + "".join(bottom_lines)
        except OSError as e:
            return f"[ERROR] Could not read file: {e}"

    return await asyncio.to_thread(_blocking_io)


async def _write_file(
    path: Annotated[str, Field(description="Workspace-relative file path to write.")],
    content: Annotated[str, Field(description="Content to write to the file.")],
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"
    if _is_read_only(path):
        return "[SYSTEM NOTICE] <error>AGENTS.md is read-only. The agent may read it for rule discovery but cannot modify project rules.</error>"
    try:
        resolved = get_executor()._resolve_path(path)

        def _blocking_io():
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")

        await asyncio.to_thread(_blocking_io)
        await _maybe_commit_memory(resolved, "write")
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
    ".sys_backup",
}


async def _search_files(
    path: str = ".",
    pattern: str | None = None,
    search_type: str | None = "filename",
) -> str:
    def _blocking_search():
        try:
            workspace_root = get_executor().workspace_root
            search_target = path if path else "."
            try:
                resolved = get_executor().resolve_file(search_target)
            except FileNotFoundError:
                resolved = (workspace_root / search_target).resolve()

            if not resolved.exists():
                return f"[ERROR] Search target path does not exist: {path}"

            target_dir = resolved if resolved.is_dir() else resolved.parent
            budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))

            search_kind = (search_type or "filename").lower()
            query = pattern.strip() if pattern else "*"

            import fnmatch
            import os
            import re

            results = []

            if search_kind == "filename":
                is_glob = any(c in query for c in "*?[")

                for root, dirs, files in os.walk(target_dir):
                    # Prune ignored directories IN-PLACE so os.walk never enters .venv, .git, etc.
                    dirs[:] = [
                        d for d in dirs
                        if d not in IGNORED_DIRECTORIES and not d.startswith(".")
                    ]

                    for fname in files:
                        fpath = Path(root) / fname
                        try:
                            rel_p = fpath.relative_to(workspace_root)
                        except ValueError:
                            rel_p = fpath

                        rel_str = str(rel_p)

                        if is_glob:
                            if fnmatch.fnmatch(fname, query) or fnmatch.fnmatch(rel_str, query):
                                results.append(f"- {rel_str}")
                        else:
                            if query.lower() in rel_str.lower():
                                results.append(f"- {rel_str}")

                header = f"--- Search Results (Filename: '{query}' in {path}) ---\n"
                if not results:
                    return f"{header}No matching files found."

                output = header + "\n".join(results)
                if len(output) > budget_chars:
                    truncated_count = len(results)
                    lines_to_keep = []
                    curr_len = len(header)
                    for r in results:
                        if curr_len + len(r) + 1 > budget_chars - 200:
                            break
                        lines_to_keep.append(r)
                        curr_len += len(r) + 1

                    stub = f"\n... [TRUNCATED: Showing {len(lines_to_keep)} of {truncated_count} matching files] ..."
                    return header + "\n".join(lines_to_keep) + stub
                return output

            elif search_kind == "content":
                if not pattern:
                    return "[ERROR] 'pattern' is required when search_type='content'."

                regex = None
                lower_query = query.lower()
                try:
                    regex = re.compile(query, re.IGNORECASE)
                except re.error:
                    regex = None

                ignored_extensions = {
                    ".png",
                    ".jpg",
                    ".jpeg",
                    ".gif",
                    ".ico",
                    ".pdf",
                    ".zip",
                    ".tar",
                    ".gz",
                    ".pyc",
                    ".db",
                    ".sqlite",
                    ".bin",
                    ".gguf",
                    ".lock",
                }

                for root, dirs, files in os.walk(target_dir):
                    # Prune ignored directories IN-PLACE
                    dirs[:] = [
                        d for d in dirs
                        if d not in IGNORED_DIRECTORIES and not d.startswith(".")
                    ]

                    for fname in files:
                        fpath = Path(root) / fname
                        if fpath.suffix.lower() in ignored_extensions:
                            continue

                        try:
                            rel_p = fpath.relative_to(workspace_root)
                        except ValueError:
                            rel_p = fpath

                        try:
                            text = fpath.read_text(encoding="utf-8", errors="ignore")
                        except Exception:
                            continue

                        for line_num, line in enumerate(text.splitlines(), start=1):
                            matched = False
                            if regex is not None:
                                if regex.search(line):
                                    matched = True
                            else:
                                if lower_query in line.lower():
                                    matched = True

                            if matched:
                                snippet = line.strip()
                                if len(snippet) > 150:
                                    snippet = snippet[:147] + "..."
                                results.append(f"{rel_p}:{line_num}: {snippet}")

                header = f"--- Search Results (Content: '{query}' in {path}) ---\n"
                if not results:
                    return f"{header}No matching text found."

                output = header + "\n".join(results)
                if len(output) > budget_chars:
                    truncated_count = len(results)
                    lines_to_keep = []
                    curr_len = len(header)
                    for r in results:
                        if curr_len + len(r) + 1 > budget_chars - 200:
                            break
                        lines_to_keep.append(r)
                        curr_len += len(r) + 1

                    stub = f"\n... [TRUNCATED: Showing {len(lines_to_keep)} of {truncated_count} content matches] ..."
                    return header + "\n".join(lines_to_keep) + stub
                return output
            else:
                return f"[ERROR] Invalid search_type: '{search_type}'. Valid options: 'filename', 'content'."
        except Exception as e:
            return f"[ERROR] Search failed: {e}"

    return await asyncio.to_thread(_blocking_search)


@toolbox.tool(
    name="file_system_op",
    description="Read, write, edit, or search files. For listing, stat, mkdir, rename, delete — use run_bash_command instead.",
)
async def file_system_op(
    action: Annotated[
        Literal["read", "write", "edit", "search"],
        Field(description="The operation to perform."),
    ],
    path: Annotated[
        str,
        Field(description="Workspace-relative path to the target file or directory."),
    ],
    content: Annotated[
        str | None,
        Field(description="Required for 'write'. The full file content to write."),
    ] = None,
    old_str: Annotated[
        str | None,
        Field(description="Required for 'edit'. The exact existing text to find (must match the file content exactly, including whitespace and indentation)."),
    ] = None,
    new_str: Annotated[
        str | None,
        Field(description="Required for 'edit'. The replacement text. Use empty string to delete the matched text."),
    ] = None,
    start_line: Annotated[
        int | None,
        Field(description="Optional for 'read'. 1-indexed line number to start reading from."),
    ] = None,
    end_line: Annotated[
        int | None,
        Field(description="Optional for 'read'. 1-indexed line number to stop reading at (inclusive)."),
    ] = None,
    pattern: Annotated[
        str | None,
        Field(description="Optional for 'search'. Glob pattern (e.g., '*.py', 'src/**/*.md') or search query term."),
    ] = None,
    search_type: Annotated[
        Literal["filename", "content"] | None,
        Field(description="Optional for 'search'. 'filename' (matches path names) or 'content' (matches text inside files). Defaults to 'filename'."),
    ] = None,
) -> str:
    if action == "read":
        return await _read_file(path, start_line, end_line)
    elif action == "write":
        if content is None:
            return "[ERROR] 'content' is required for 'write' action."
        return await _write_file(path, content)
    elif action == "edit":
        if old_str is None:
            return "[ERROR] 'old_str' is required for 'edit' action. Provide the exact text to find in the file."
        if new_str is None:
            return "[ERROR] 'new_str' is required for 'edit' action. Provide the replacement text (use empty string to delete)."
            
        if _is_system_prompt(path):
            return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"
        if _is_read_only(path):
            return "[SYSTEM NOTICE] <error>AGENTS.md is read-only. The agent may read it for rule discovery but cannot modify project rules.</error>"
            
        try:
            resolved = get_executor().resolve_file(path)
        except FileNotFoundError as e:
            return str(e)

        def _blocking_edit():
            file_content = resolved.read_text(encoding="utf-8")
            
            if old_str not in file_content:
                return None, f"[ERROR] Could not find the specified `old_str` in {path}. Exact match failed — ensure spacing, indentation, and line breaks are perfect.\nRequested old_str:\n{old_str}\n"
            
            count = file_content.count(old_str)
            if count > 1:
                return None, f"[ERROR] Ambiguous match. `old_str` appears {count} times in the file. Include more surrounding context to make the match unique."
            
            new_content = file_content.replace(old_str, new_str, 1)
            resolved.write_text(new_content, encoding="utf-8")
            
            # Generate a compact unified diff for visibility
            import difflib
            old_lines = file_content.splitlines(keepends=True)
            new_lines = new_content.splitlines(keepends=True)
            diff_lines = list(difflib.unified_diff(
                old_lines, new_lines,
                fromfile=f"a/{path}", tofile=f"b/{path}",
                n=3,  # 3 lines of context
            ))
            diff_text = "".join(diff_lines).rstrip()
            return diff_text, None
            
        diff_text, err = await asyncio.to_thread(_blocking_edit)
        if err: return err
        await _maybe_commit_memory(resolved, "edit")
        return f"[SYSTEM SUCCESS] Applied edit to {path}\n\n```diff\n{diff_text}\n```"
    elif action == "search":
        return await _search_files(path=path, pattern=pattern, search_type=search_type)
    else:
        return f"[ERROR] Unknown action: {action}. Valid actions: read, write, edit, search."


