# Citrine v0.2.0
# src/tools/builtin/git_ops.py
# Version: 2
# Purpose: Built-in tools for git operations.
# Primary: git_op

from src.tools.tool_executor import toolbox, get_executor
from pydantic import Field
from typing import Annotated, Literal
from src.tools.subprocess_utils import run_async_subprocess
from src.tools.builtin.file_ops import _path_hint


@toolbox.tool(
    name="git_op",
    description="Perform a git operation. All paths are WORKSPACE-RELATIVE (e.g., 'src/main.py'). Actions: log (commit history), blame (who changed each line), commit (record changes), status (working tree state), diff (file differences).",
)
async def git_op(
    action: Literal["log", "blame", "commit", "status", "diff"],
    path: Annotated[
        str | None,
        Field(description="Workspace-relative file path (for log, blame, or diff)."),
    ] = None,
    message: Annotated[
        str | None,
        Field(description="Commit message (required for 'commit' action)."),
    ] = None,
    n: Annotated[int, Field(description="Number of commits to show (for 'log').")] = 10,
) -> str:
    resolved_str = None
    if path:
        resolved = get_executor()._resolve_path(path)
        # For blame, the file must exist in the working tree.
        # For log/diff, it might be a deleted file or a path spec, so we don't strictly enforce .exists() but we can still check it to provide hints if it fails later.
        if action == "blame" and not resolved.exists():
            hint = _path_hint(path)
            return f"[ERROR] File not found: {path}.{hint}"
        resolved_str = str(resolved)
    else:
        resolved_str = str(get_executor().workspace_root)

    cmd = []
    
    if action == "log":
        cmd = ["git", "log", f"-n{n}", "--oneline"]
        if path:
            cmd.append(resolved_str)
            
    elif action == "blame":
        if not path:
            return "[ERROR] 'path' is required for 'blame' action."
        cmd = ["git", "blame", resolved_str]
        
    elif action == "commit":
        if not message:
            return "[ERROR] 'message' is required for 'commit' action."
        cmd = ["git", "commit", "-m", message]
        
    elif action == "status":
        cmd = ["git", "status", "-s"]
        
    elif action == "diff":
        cmd = ["git", "diff"]
        if path:
            cmd.append(resolved_str)

    try:
        returncode, stdout, stderr = await run_async_subprocess(
            cmd, cwd=str(get_executor().workspace_root), timeout=20
        )
        if returncode != 0:
            hint = _path_hint(path) if path else ""
            error_msg = stderr.strip() if stderr else stdout.strip()
            return f"[ERROR] git {action} failed: {error_msg}.{hint}"
            
        if action == "status":
            return stdout or "Working tree clean."
        elif action == "diff":
            return stdout or "No differences."
        elif action == "log":
            return stdout or "No commits."
        elif action == "blame":
            return stdout or "No blame info."
        elif action == "commit":
            return stdout or "Committed."
            
    except Exception as e:
        return f"[ERROR] git {action} failed: {e}"
