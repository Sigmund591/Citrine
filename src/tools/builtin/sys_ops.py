# Citrine v0.1.0
# src/tools/builtin/sys_ops.py
# Version: 1
# Purpose: Built-in tools for system operations.
# Primary: run_python_snippet, get_env, run_bash_command.

from src.tools.tool_executor import mcp, get_executor
from pydantic import Field
from typing import Annotated, Any
import os
import sys
import tempfile
import asyncio
from src.tools.subprocess_utils import run_async_subprocess


@mcp.tool(
    name="run_python_snippet",
    description="Execute arbitrary Python code in a sandboxed environment.",
)
async def run_python_snippet(
    code: Annotated[str, Field(description="Python code to execute in the sandbox.")],
) -> str:
    if "identity.md" in code:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(code)
            temp_path = f.name

        try:
            returncode, stdout, stderr = await run_async_subprocess(
                [sys.executable, "-I", temp_path],
                cwd=str(get_executor().workspace_root),
                timeout=10,
                is_shell=False,
            )
        except asyncio.TimeoutError:
            return "[ERROR] Python snippet execution timed out after 10 seconds."

        output = stdout
        if stderr:
            if output:
                output += "\n"
            output += f"[STDERR]\n{stderr}"

        if returncode != 0:
            return f"[ERROR] Script exited with code {returncode}:\n{output}"

        return output or "[SYSTEM SUCCESS] (executed successfully with no output)"
    except Exception as e:
        return f"[ERROR] Execution failed: {e}"
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


@mcp.tool(
    name="get_env", description="Get all environment variables visible to the sandbox."
)
def get_env() -> str:
    sensitive_keys = [
        "KEY",
        "TOKEN",
        "SECRET",
        "PASSWORD",
        "CREDENTIAL",
        "PASS",
        "AUTH",
        "PRIVATE",
        "BEARER",
        "SIGNATURE",
        "SESSION",
        "COOKIE",
        "PAT",
        "DSN",
        "WEBHOOK",
    ]
    env_vars = []
    for k, v in os.environ.items():
        if any(s in k.upper() for s in sensitive_keys):
            env_vars.append(f"{k}=***MASKED***")
        else:
            env_vars.append(f"{k}={v}")
    return "\n".join(env_vars)


@mcp.tool(
    name="run_bash_command",
    description="Execute a bash command in the workspace (e.g., pytest). 30s timeout.",
)
async def run_bash_command(
    command: Annotated[
        str,
        Field(description="The bash command to run (e.g., 'pytest', 'npm run build')."),
    ],
) -> str:
    if "identity.md" in command:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    
    forbidden_commands = ["rm -rf", "sudo", "mkfs", "chown"]
    if any(cmd in command for cmd in forbidden_commands):
        return "[TOOL ERROR] Command blocked by security policy."
    try:
        try:
            returncode, stdout, stderr = await run_async_subprocess(
                command,
                cwd=str(get_executor().workspace_root),
                timeout=30,
                is_shell=True,
            )
        except asyncio.TimeoutError:
            return "[ERROR] Bash command timed out after 30 seconds."

        output = stdout
        if stderr:
            if output:
                output += "\n"
            output += f"[STDERR]\n{stderr}"

        if returncode != 0:
            return f"[ERROR] Command exited with code {returncode}:\n{output}"

        return output or "[SYSTEM SUCCESS] (executed successfully with no output)"
    except Exception as e:
        return f"[ERROR] Execution failed: {e}"


@mcp.tool(
    name="list_workspaces",
    description="Returns a list of all active workspaces the user has been working on.",
)
def list_workspaces() -> str:
    master_index_path = get_executor().install_dir / ".citrine" / "MASTER_INDEX.md"
    if not master_index_path.exists():
        return "[INFO] No active workspaces found. You are currently in the first one."
    try:
        return master_index_path.read_text(encoding="utf-8")
    except Exception as e:
        return f"[ERROR] Could not read workspace registry: {e}"


@mcp.tool(
    name="final_response",
    description="Call this tool to deliver your final, formatted answer to the user once you have gathered all necessary information. Do not output text directly; you MUST use this tool to answer.",
)
def final_response(
    content: Annotated[
        str, Field(description="The complete, final markdown response to show the human.")
    ]
) -> str:
    """This function is an intercept target; it will be caught by the ReAct loop."""
    return "SUCCESS"
