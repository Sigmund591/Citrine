# Citrine v0.2.0
# src/tools/builtin/file_ops.py
# Version: 2
# Purpose: Built-in tools for file system operations.
# Primary: read_file, write_file, list_dir, stat_file, patch_file.

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated, Any, Literal
import os
import asyncio
from src.tools.subprocess_utils import run_async_subprocess
from pathlib import Path
from src.core import config as citrine_config

INJECTED_PROMPT_FILES = {
    "identity.md",
    "FILE_TREE.md",
    "MEMORY.md",
    "USER.md",
    "AGENTS.md",
    "skills.yaml",
}


def _is_system_prompt(path: str | Path) -> bool:
    """Check if the given path targets a file already injected into the context."""
    path_str = str(path)
    return any(f in path_str for f in INJECTED_PROMPT_FILES)


async def _maybe_commit_memory(resolved_path: Path, action: str):
    """If the operation modified the semantic memory repository, create an atomic commit.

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
        resolved = get_executor()._resolve_path(path)
        if not resolved.is_file():
            return f"[ERROR] File not found: {path}"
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


async def _list_dir(
    path: Annotated[str, Field(description="Workspace-relative directory path.")] = ".",
) -> str:
    def _blocking_io():
        resolved = get_executor()._resolve_path(path)
        if not resolved.is_dir():
            return f"[ERROR] Directory not found: {path}"
        try:
            entries = sorted(
                (e.name + "/" if e.is_dir() else e.name) for e in os.scandir(resolved)
            )
            return "\n".join(entries) if entries else "(empty directory)"
        except OSError as e:
            return f"[ERROR] Could not list directory: {e}"

    return await asyncio.to_thread(_blocking_io)


async def _stat_file(
    path: Annotated[str, Field(description="Workspace-relative file path to stat.")],
) -> str:
    def _blocking_io():
        resolved = get_executor()._resolve_path(path)
        if not resolved.exists():
            return f"[ERROR] File not found: {path}"
        try:
            st = os.stat(resolved)
            import datetime

            mtime = datetime.datetime.fromtimestamp(st.st_mtime).isoformat()
            size = st.st_size
            is_binary = False
            line_count = 0

            if resolved.is_file():
                try:
                    with open(resolved, "rb") as f:
                        chunk = f.read(1024)
                        if b"\0" in chunk:
                            is_binary = True
                except Exception:
                    pass

                if not is_binary:
                    try:
                        with open(resolved, "r", encoding="utf-8", errors="ignore") as f:
                            line_count = sum(1 for _ in f)
                    except Exception:
                        pass

            info = [
                f"Path: {path}",
                "Exists: True",
                f"Type: {'Directory' if resolved.is_dir() else 'File'}",
                f"Size: {size} bytes",
                f"Modified: {mtime}",
            ]
            if resolved.is_file():
                info.append(f"Is Binary: {is_binary}")
                if not is_binary:
                    info.append(f"Lines: {line_count}")

            return "\n".join(info)
        except Exception as e:
            return f"[ERROR] stat_file failed: {e}"

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="patch_file", description="Apply a simple string replacement patch to a file."
)
async def patch_file(
    path: str,
    search_string: str,
    replace_string: str,
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"
    resolved = get_executor()._resolve_path(path)
    if not resolved.is_file():
        return f"[ERROR] File not found: {path}"

    try:
        def _blocking_io():
            content = resolved.read_text(encoding="utf-8")
            count = content.count(search_string)
            if count == 0:
                return "[ERROR] search_string not found in file. Ensure exact matching including whitespace/newlines."
            if count > 1:
                return f"[ERROR] search_string found {count} times. Please provide a more unique search block."

            new_content = content.replace(search_string, replace_string)
            resolved.write_text(new_content, encoding="utf-8")
            return None  # Success sentinel

        error = await asyncio.to_thread(_blocking_io)
        if error is not None:
            return error
        await _maybe_commit_memory(resolved, "patch")
        return f"[SYSTEM SUCCESS] Successfully patched {path}"
    except Exception as e:
        return f"[ERROR] Could not patch file: {e}"


async def _rename_file(
    old_path: Annotated[str, Field(description="Current workspace-relative path.")],
    new_path: Annotated[str, Field(description="New workspace-relative path.")],
) -> str:
    if _is_system_prompt(old_path) or _is_system_prompt(new_path):
        return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"
    try:
        old_res = get_executor()._resolve_path(old_path)
        new_res = get_executor()._resolve_path(new_path)
        if not old_res.exists():
            return f"[ERROR] Source {old_path} not found."

        def _blocking_io():
            new_res.parent.mkdir(parents=True, exist_ok=True)
            os.rename(old_res, new_res)

        await asyncio.to_thread(_blocking_io)
        await _maybe_commit_memory(new_res, f"rename from {old_path}")
        return f"[SYSTEM SUCCESS] Successfully renamed {old_path} to {new_path}"
    except Exception as e:
        return f"[ERROR] Rename failed: {e}"


async def _delete_file(
    path: Annotated[str, Field(description="Workspace-relative path to delete.")],
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"

    forbidden_indicators = [".git", ".citrine"]
    if any(ind in path for ind in forbidden_indicators):
        return "[TOOL ERROR] Command blocked by security policy."

    try:
        resolved = get_executor()._resolve_path(path)
        if not resolved.exists():
            return f"[ERROR] {path} not found."

        def _blocking_io():
            if resolved.is_dir():
                import shutil

                shutil.rmtree(resolved)
            else:
                os.remove(resolved)

        await asyncio.to_thread(_blocking_io)
        await _maybe_commit_memory(resolved, "delete")
        return f"[SYSTEM SUCCESS] Successfully deleted {path}"
    except Exception as e:
        return f"[ERROR] Delete failed: {e}"


async def _mkdir(
    path: Annotated[
        str, Field(description="Workspace-relative directory path to create.")
    ],
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>This file is a core system prompt/memory and is managed by the framework. Manual edits aborted.</error>"
    try:
        resolved = get_executor()._resolve_path(path)

        def _blocking_io():
            resolved.mkdir(parents=True, exist_ok=True)

        await asyncio.to_thread(_blocking_io)
        await _maybe_commit_memory(resolved, "mkdir")
        return f"[SYSTEM SUCCESS] Successfully created directory {path}"
    except Exception as e:
        return f"[ERROR] Mkdir failed: {e}"


@toolbox.tool(
    name="apply_edits",
    description="Apply multiple SEARCH/REPLACE blocks across files atomically.",
)
async def apply_edits(
    edit_blocks: Annotated[
        str,
        Field(
            description="""The edits to apply, formatted exactly as:
path/to/file.py
<<<<<<< SEARCH
exact text to find
=======
text to replace with
>>>>>>> REPLACE

You can include multiple blocks for multiple files.
"""
        ),
    ],
) -> str:
    if _is_system_prompt(edit_blocks):
        return "[SYSTEM NOTICE] <error>System prompts are locked and cannot be edited manually.</error>"
    import re
    # Parse SEARCH/REPLACE blocks.
    # Format is:
    # path/to/file.py
    # <<<<<<< SEARCH
    # text
    # =======
    # text
    # >>>>>>> REPLACE

    # Strip markdown fences
    edit_blocks = re.sub(r"^```\w*\n|^```$", "", edit_blocks, flags=re.MULTILINE)

    block_pattern = re.compile(
        r"^([^<\n]+?)\s*\n+<<<<<<< SEARCH\n(.*?)=======\n(.*?)>>>>>>> REPLACE",
        re.MULTILINE | re.DOTALL,
    )

    matches = block_pattern.findall(edit_blocks)
    if not matches:
        return "[ERROR] No valid SEARCH/REPLACE blocks found. Ensure you follow the exact formatting."

    file_edits = {}
    for match in matches:
        path = match[0].strip()
        search_text = match[1]
        replace_text = match[2]
        # Strip a single trailing newline from search/replace if present to handle block formatting quirks
        if search_text.endswith("\n"):
            search_text = search_text[:-1]
        if replace_text.endswith("\n"):
            replace_text = replace_text[:-1]

        if path not in file_edits:
            file_edits[path] = []
        file_edits[path].append((search_text, replace_text))

    results = []
    # Pass 1: validate ALL blocks across ALL files, building staged content in memory.
    # Nothing is written to disk until every block has matched successfully.
    staged = {}

    def _validate_and_stage():
        """Read files and validate all edit blocks. Returns (staged_dict, results_list) or error string."""
        _staged = {}
        _results = []
        for path, edits in file_edits.items():
            try:
                resolved = get_executor()._resolve_path(path)
                if not resolved.is_file():
                    return f"[ERROR] File not found: {path}. No files were modified."

                content = resolved.read_text(encoding="utf-8")
                new_content = content

                for search_text, replace_text in edits:
                    # 1. Exact match
                    if search_text in new_content:
                        count = new_content.count(search_text)
                        if count > 1:
                            return f"[ERROR] Ambiguous exact match in {path}. The search block appears {count} times. Provide more context. Aborting."
                        new_content = new_content.replace(search_text, replace_text)
                        continue

                    else:
                        return f"[ERROR] Could not match SEARCH block in {path}. Exact match failed. Ensure spacing and indents are perfect. Try smaller blocks, use patch_file, or use read_symbol to get the exact lines first.\nRequested Search:\n{search_text}\n"

                # All edits for this file matched in memory. Stage for atomic write.
                _staged[resolved] = new_content
                _results.append(f"Validated {len(edits)} edits for {path}.")

            except Exception as e:
                return f"[ERROR] Failed while validating edits for {path}: {e}. No files were modified."
        return (_staged, _results)

    validation = await asyncio.to_thread(_validate_and_stage)
    if isinstance(validation, str):
        return validation  # Early error
    staged, results = validation

    # Pass 2: every block validated. Now write atomically.
    def _write_staged():
        for resolved_path, new_content in staged.items():
            resolved_path.write_text(new_content, encoding="utf-8")

    await asyncio.to_thread(_write_staged)
    for resolved_path in staged:
        await _maybe_commit_memory(resolved_path, "apply_edits")
    results.append(
        f"[SYSTEM SUCCESS] Applied edits across {len(staged)} file(s) atomically."
    )
    return "\n".join(results)


@toolbox.tool(
    name="file_system_op",
    description="Perform a standard file system operation.",
)
async def file_system_op(
    action: Literal["read", "write", "list", "stat", "rename", "delete", "mkdir"],
    path: str,
    content: str | None = None,
    new_path: str | None = None,
    start_line: int | None = None,
    end_line: int | None = None,
) -> str:
    if action == "read":
        return await _read_file(path, start_line, end_line)
    elif action == "write":
        if content is None:
            return "[ERROR] 'content' is required for 'write' action."
        return await _write_file(path, content)
    elif action == "list":
        return await _list_dir(path)
    elif action == "stat":
        return await _stat_file(path)
    elif action == "rename":
        if new_path is None:
            return "[ERROR] 'new_path' is required for 'rename' action."
        return await _rename_file(path, new_path)
    elif action == "delete":
        return await _delete_file(path)
    elif action == "mkdir":
        return await _mkdir(path)
    else:
        return f"[ERROR] Unknown action: {action}"
