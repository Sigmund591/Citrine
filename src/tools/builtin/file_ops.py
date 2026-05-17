# Citrine v0.0.1
# src/tools/builtin/file_ops.py
# Version: 1
# Purpose: Built-in tools for file system operations.
# Primary: read_file, write_file, list_dir, stat_file, patch_file.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
from pathlib import Path

def _maybe_commit_memory(context: Any, resolved_path: Path, action: str):
    """If the operation modified the semantic memory repository, create an atomic commit."""
    try:
        memory_dir = context.workspace_root / ".citrine" / "memory"
        if not resolved_path.is_relative_to(memory_dir):
            return
            
        parts = resolved_path.relative_to(memory_dir).parts
        if "sessions" in parts or "turns" in parts:
            return
            
        subprocess.run(["git", "add", "."], cwd=str(memory_dir), capture_output=True)
        rel_name = resolved_path.relative_to(memory_dir)
        subprocess.run(["git", "commit", "-m", f"Auto-memory: {action} {rel_name}"], cwd=str(memory_dir), capture_output=True)
    except Exception:
        pass


class ReadFileArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to read.")
    start_line: int | None = Field(None, description="Optional 1-indexed line number to start reading from.")
    end_line: int | None = Field(None, description="Optional 1-indexed line number to stop reading at (inclusive).")

@registry.register(
    name="read_file",
    description="Read the full text contents of a single file.",
    schema=ReadFileArgs
)
def read_file(path: str, start_line: int | None = None, end_line: int | None = None, context: Any = None) -> str:
    if "identity.md" in path or "soul.md" in path:
        return "[SYSTEM NOTICE] file content already injected to system prompt"
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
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
        return context._cap(header + "".join(numbered_lines))
    except OSError as e:
        return f"[ERROR] Could not read file: {e}"

class WriteFileArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to write.")
    content: str = Field(..., description="Content to write to the file.")

@registry.register(
    name="write_file",
    description="Write content to a file within the workspace.",
    schema=WriteFileArgs
)
def write_file(path: str, content: str, context: Any = None) -> str:
    if "identity.md" in path or "soul.md" in path:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        resolved = context._resolve_path(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
        _maybe_commit_memory(context, resolved, "write")
        return f"Successfully wrote to {path}"
    except ValueError as e:
        return f"[ERROR] {e}"
    except Exception as e:
        return f"[ERROR] Could not write file: {e}"

class ListDirArgs(BaseModel):
    path: str = Field(default=".", description="Workspace-relative directory path.")

@registry.register(
    name="list_dir",
    description="List the immediate contents of a directory.",
    schema=ListDirArgs
)
def list_dir(path: str, context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
    if not resolved.is_dir():
        return f"[ERROR] Directory not found: {path}"
    try:
        entries = sorted((e.name + "/" if e.is_dir() else e.name) for e in os.scandir(resolved))
        return context._cap("\n".join(entries) if entries else "(empty directory)")
    except OSError as e:
        return f"[ERROR] Could not list directory: {e}"

class StatFileArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to stat.")

@registry.register(
    name="stat_file",
    description="Get file metadata (size, lines, mtime, is_binary).",
    schema=StatFileArgs
)
def stat_file(path: str, context: Any = None) -> str:
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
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
                with open(resolved, 'rb') as f:
                    chunk = f.read(1024)
                    if b'\0' in chunk:
                        is_binary = True
            except Exception:
                pass
            
            if not is_binary:
                try:
                    with open(resolved, 'r', encoding='utf-8', errors='ignore') as f:
                        line_count = sum(1 for _ in f)
                except Exception:
                    pass
        
        info = [
            f"Path: {path}",
            f"Exists: True",
            f"Type: {'Directory' if resolved.is_dir() else 'File'}",
            f"Size: {size} bytes",
            f"Modified: {mtime}"
        ]
        if resolved.is_file():
            info.append(f"Is Binary: {is_binary}")
            if not is_binary:
                info.append(f"Lines: {line_count}")
                
        return "\n".join(info)
    except Exception as e:
        return f"[ERROR] stat_file failed: {e}"

class PatchFileArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative file path to patch.")
    search_string: str = Field(..., min_length=1, description="The exact string block to find and replace.")
    replace_string: str = Field(..., description="The string to replace it with.")

@registry.register(
    name="patch_file",
    description="Apply a simple string replacement patch to a file.",
    schema=PatchFileArgs
)
def patch_file(path: str, search_string: str, replace_string: str, context: Any = None) -> str:
    if "identity.md" in path or "soul.md" in path:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        resolved = context._resolve_path(path)
    except ValueError as e:
        return f"[ERROR] {e}"
    if not resolved.is_file():
        return f"[ERROR] File not found: {path}"
    
    try:
        content = resolved.read_text(encoding="utf-8")
        count = content.count(search_string)
        if count == 0:
            return "[ERROR] search_string not found in file. Ensure exact matching including whitespace/newlines."
        if count > 1:
            return f"[ERROR] search_string found {count} times. Please provide a more unique search block."
            
        new_content = content.replace(search_string, replace_string)
        resolved.write_text(new_content, encoding="utf-8")
        _maybe_commit_memory(context, resolved, "patch")
        return f"Successfully patched {path}"
    except Exception as e:
        return f"[ERROR] Could not patch file: {e}"

class RenameFileArgs(BaseModel):
    old_path: str = Field(..., min_length=1, description="Current workspace-relative path.")
    new_path: str = Field(..., min_length=1, description="New workspace-relative path.")

@registry.register(
    name="rename_file",
    description="Rename or move a file or directory.",
    schema=RenameFileArgs
)
def rename_file(old_path: str, new_path: str, context: Any = None) -> str:
    if "identity.md" in old_path or "identity.md" in new_path or "soul.md" in old_path or "soul.md" in new_path:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        old_res = context._resolve_path(old_path)
        new_res = context._resolve_path(new_path)
        if not old_res.exists():
            return f"[ERROR] Source {old_path} not found."
        new_res.parent.mkdir(parents=True, exist_ok=True)
        os.rename(old_res, new_res)
        _maybe_commit_memory(context, new_res, f"rename from {old_path}")
        return f"Successfully renamed {old_path} to {new_path}"
    except Exception as e:
        return f"[ERROR] Rename failed: {e}"

class DeleteFileArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative path to delete.")

@registry.register(
    name="delete_file",
    description="Delete a file or directory.",
    schema=DeleteFileArgs
)
def delete_file(path: str, context: Any = None) -> str:
    if "identity.md" in path or "soul.md" in path:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        resolved = context._resolve_path(path)
        if not resolved.exists():
            return f"[ERROR] {path} not found."
        if resolved.is_dir():
            import shutil
            shutil.rmtree(resolved)
        else:
            os.remove(resolved)
        _maybe_commit_memory(context, resolved, "delete")
        return f"Successfully deleted {path}"
    except Exception as e:
        return f"[ERROR] Delete failed: {e}"

class MkdirArgs(BaseModel):
    path: str = Field(..., min_length=1, description="Workspace-relative directory path to create.")

@registry.register(
    name="mkdir",
    description="Create a new directory and any necessary parent directories.",
    schema=MkdirArgs
)
def mkdir(path: str, context: Any = None) -> str:
    if "identity.md" in path or "soul.md" in path:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        resolved = context._resolve_path(path)
        resolved.mkdir(parents=True, exist_ok=True)
        _maybe_commit_memory(context, resolved, "mkdir")
        return f"Successfully created directory {path}"
    except Exception as e:
        return f"[ERROR] Mkdir failed: {e}"

class ApplyEditsArgs(BaseModel):
    edit_blocks: str = Field(..., description="""The edits to apply, formatted exactly as:
path/to/file.py
<<<<<<< SEARCH
exact text to find
=======
text to replace with
>>>>>>> REPLACE

You can include multiple blocks for multiple files.
""")

@registry.register(
    name="apply_edits",
    description="Apply multiple SEARCH/REPLACE blocks across files atomically.",
    schema=ApplyEditsArgs
)
def apply_edits(edit_blocks: str, context: Any = None) -> str:
    if "identity.md" in edit_blocks or "soul.md" in edit_blocks:
        return "[SYSTEM NOTICE] System prompts are locked and cannot be edited."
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
    edit_blocks = re.sub(r'^```\w*\n|^```$', '', edit_blocks, flags=re.MULTILINE)
    
    block_pattern = re.compile(
        r'^([^<\n]+?)\s*\n+<<<<<<< SEARCH\n(.*?)=======\n(.*?)>>>>>>> REPLACE',
        re.MULTILINE | re.DOTALL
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
        if search_text.endswith('\n'): search_text = search_text[:-1]
        if replace_text.endswith('\n'): replace_text = replace_text[:-1]
        
        if path not in file_edits:
            file_edits[path] = []
        file_edits[path].append((search_text, replace_text))
        
    results = []
    # Pass 1: validate ALL blocks across ALL files, building staged content in memory.
    # Nothing is written to disk until every block has matched successfully.
    staged = {}
    for path, edits in file_edits.items():
        try:
            resolved = context._resolve_path(path)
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
                    
                # 2. Whitespace-normalized match
                def normalize_ws(text):
                    # Collapse leading space/tabs into generic indent marker, strip trailing
                    lines = []
                    for line in text.splitlines():
                        stripped = line.strip()
                        if not stripped: continue
                        lines.append(stripped)
                    return "\n".join(lines)
                    
                norm_search = normalize_ws(search_text)
                if not norm_search:
                    return f"[ERROR] Empty search block in {path}. Aborting."
                    
                # Build map of normalized file lines to original
                file_lines = new_content.splitlines()
                norm_to_orig = {}
                norm_file = []
                for i, line in enumerate(file_lines):
                    stripped = line.strip()
                    if stripped:
                        norm_file.append(stripped)
                        norm_to_orig[len(norm_file) - 1] = i
                
                norm_file_text = "\n".join(norm_file)
                
                if norm_search in norm_file_text:
                    # Attempt to find which lines it mapped to
                    count = norm_file_text.count(norm_search)
                    if count == 1:
                        # Reconstruct exact match from original lines
                        idx = norm_file_text.index(norm_search)
                        preceding = norm_file_text[:idx]
                        start_norm_idx = preceding.count('\n')
                        end_norm_idx = start_norm_idx + len(norm_search.splitlines()) - 1
                        
                        start_orig = norm_to_orig.get(start_norm_idx)
                        end_orig = norm_to_orig.get(end_norm_idx)
                        
                        if start_orig is not None and end_orig is not None:
                            actual_search_text = "\n".join(file_lines[start_orig:end_orig+1]) + ("\n" if end_orig < len(file_lines)-1 or new_content.endswith("\n") else "")
                            # Apply
                            new_content = new_content.replace(actual_search_text, replace_text)
                            results.append(f"Fuzzy (whitespace) match succeeded for block in {path}.")
                            continue
                            
                # 3. Anchor match (first and last non-empty line)
                search_lines = [l for l in search_text.splitlines() if l.strip()]
                if len(search_lines) >= 2:
                    first_line = search_lines[0].strip()
                    last_line = search_lines[-1].strip()
                    
                    # Find all occurrences of first line and last line in norm_file
                    potential_matches = []
                    for i, line in enumerate(norm_file):
                        if line == first_line:
                            for j in range(i + 1, min(i + 200, len(norm_file))): # Search ahead up to 200 lines
                                if norm_file[j] == last_line:
                                    potential_matches.append((i, j))
                                    break
                                    
                    if len(potential_matches) == 1:
                        start_norm_idx, end_norm_idx = potential_matches[0]
                        start_orig = norm_to_orig.get(start_norm_idx)
                        end_orig = norm_to_orig.get(end_norm_idx)
                        if start_orig is not None and end_orig is not None:
                            actual_search_text = "\n".join(file_lines[start_orig:end_orig+1]) + ("\n" if end_orig < len(file_lines)-1 or new_content.endswith("\n") else "")
                            new_content = new_content.replace(actual_search_text, replace_text)
                            results.append(f"Anchor match succeeded for block in {path}.")
                            continue
                            
                return f"[ERROR] Could not match SEARCH block in {path}. Either the text doesn't exist, or the anchor lines (first/last) are >200 lines apart. Try smaller blocks.\nRequested Search:\n{search_text}\n"
                
            # All edits for this file matched in memory. Stage for atomic write.
            staged[resolved] = new_content
            results.append(f"Validated {len(edits)} edits for {path}.")
            
        except Exception as e:
            return f"[ERROR] Failed while validating edits for {path}: {e}. No files were modified."
            
    # Pass 2: every block validated. Now write atomically.
    for resolved_path, new_content in staged.items():
        resolved_path.write_text(new_content, encoding="utf-8")
        _maybe_commit_memory(context, resolved_path, "apply_edits")
    results.append(f"Applied edits across {len(staged)} file(s) atomically.")
    return "\n".join(results)
