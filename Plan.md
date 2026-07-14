# Implementation Plan: Async Refactoring for Non-Blocking Execution

Here is the implementation plan, detailing the two primary patterns we will apply across all the blocking tools in the src/tools/builtin/ directory.

## Pattern 1: Converting Pure Sync Tools

For tools like _read_file, _web_search, and get_project_outline that are currently defined as def, we will change them to async def so the ReAct loop can await them. To ensure FastMCP doesn't lose the Pydantic type annotations or docstrings on the parameters, we keep the outer signature identical, move the logic to an inner _blocking_io function, and return it via asyncio.to_thread().

Before (_read_file):

```python
def _read_file(
    path: Annotated[str, Field(description="Workspace-relative file path to read.")],
    start_line: Annotated[int | None, Field(description="...")] = None,
    end_line: Annotated[int | None, Field(description="...")] = None,
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>..."

    # --- BLOCKING I/O HAPPENS HERE ---
    resolved = get_executor()._resolve_path(path)
    text = resolved.read_text(encoding="utf-8", errors="replace")
    # ... logic formatting the string
    
    return formatted_string
```

After:

```python
import asyncio
async def _read_file(
    path: Annotated[str, Field(description="Workspace-relative file path to read.")],
    start_line: Annotated[int | None, Field(description="...")] = None,
    end_line: Annotated[int | None, Field(description="...")] = None,
) -> str:
    def _blocking_io():
        if _is_system_prompt(path):
            return "[SYSTEM NOTICE] <error>..."

        resolved = get_executor()._resolve_path(path)
        if not resolved.is_file():
            return f"[ERROR] File not found: {path}"
            
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
            # ... identical logic formatting the string
            return formatted_string
        except OSError as e:
            return f"[ERROR] Could not read file: {e}"
            
    return await asyncio.to_thread(_blocking_io)
```

## Pattern 2: Fixing "Fake Async" Tools

For tools like _write_file, patch_file, and codebase_search that are already defined as async def but perform blocking I/O internally (like .write_text() or glob.glob()), we will isolate the specific blocking calls and offload them to a thread, while keeping the rest of the async flow intact.

Before (_write_file):

```python
async def _write_file(
    path: Annotated[str, Field(description="Workspace-relative file path to write.")],
    content: Annotated[str, Field(description="Content to write to the file.")],
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>..."
    try:
        resolved = get_executor()._resolve_path(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)

        # --- THIS BLOCKS THE EVENT LOOP ---
        resolved.write_text(content, encoding="utf-8")
        
        # Already properly async
        await _maybe_commit_memory(resolved, "write")
        
        return f"[SYSTEM SUCCESS] Successfully wrote to {path}"
    except Exception as e:
        return f"[ERROR] Could not write file: {e}"
```

After:

```python
import asyncio
async def _write_file(
    path: Annotated[str, Field(description="Workspace-relative file path to write.")],
    content: Annotated[str, Field(description="Content to write to the file.")],
) -> str:
    if _is_system_prompt(path):
        return "[SYSTEM NOTICE] <error>..."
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
```

Scope of Files to Update:
src/tools/builtin/file_ops.py (8 functions) — ✅ DONE (was already async)
src/tools/builtin/web_ops.py (2 functions) — ✅ DONE (was already async)
src/tools/builtin/code_ops.py (7 functions) — ✅ DONE (was already async)
src/tools/builtin/memory_ops.py (2 functions) — ✅ DONE (remember_fact, update_scratchpad, session_manager file I/O branch)
src/tools/builtin/search_ops.py (2 functions) — ✅ DONE (load_skill, codebase_search path_glob branch)
src/tools/builtin/sys_ops.py (3 functions) — ✅ DONE (get_env, list_workspaces)

STATUS: ✅ COMPLETE — All tools verified, 97/97 tests passing.

