# Citrine v0.0.8
# src/tools/builtin/sys_ops.py
# Version: 1
# Purpose: Built-in tools for system operations.
# Primary: run_python_snippet, get_env, run_bash_command.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
import tempfile
import asyncio
from pathlib import Path

class RunPythonArgs(BaseModel):
    code: str = Field(..., min_length=1, description="Python code to execute in the sandbox.")

@registry.register(
    name="run_python_snippet",
    description="Execute arbitrary Python code in a sandboxed environment.",
    schema=RunPythonArgs,
    locked=True
)
async def run_python_snippet(code: str, context: Any = None) -> str:
    if "identity.md" in code:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
            f.write(code)
            temp_path = f.name

        process = await asyncio.create_subprocess_exec(
            sys.executable, "-I", temp_path,
            cwd=str(context.workspace_root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10)
        except asyncio.TimeoutError:
            process.kill()
            return "[ERROR] Python snippet execution timed out after 10 seconds."

        output = stdout.decode('utf-8') if stdout else ""
        if stderr:
            if output:
                output += "\n"
            output += f"[STDERR]\n{stderr.decode('utf-8')}"

        if process.returncode != 0:
            return f"[ERROR] Script exited with code {process.returncode}:\n{output}"

        return output or "(executed successfully with no output)"
    except Exception as e:
        return f"[ERROR] Execution failed: {e}"
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass

class NoArgs(BaseModel):
    """For tools that take no arguments (e.g., get_project_outline, get_env)."""
    pass

@registry.register(
    name="get_env",
    description="Get all environment variables visible to the sandbox.",
    schema=NoArgs
)
def get_env(context: Any = None) -> str:
    sensitive_keys = ['KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'CREDENTIAL', 'PASS', 'AUTH', 'PRIVATE', 'BEARER', 'SIGNATURE', 'SESSION', 'COOKIE', 'PAT', 'DSN', 'WEBHOOK']
    env_vars = []
    for k, v in os.environ.items():
        if any(s in k.upper() for s in sensitive_keys):
            env_vars.append(f"{k}=***MASKED***")
        else:
            env_vars.append(f"{k}={v}")
    return "\n".join(env_vars)

class BashCommandArgs(BaseModel):
    command: str = Field(..., min_length=1, description="The bash command to run (e.g., 'pytest', 'npm run build').")

@registry.register(
    name="run_bash_command",
    description="Execute a bash command in the workspace (e.g., pytest). 30s timeout.",
    schema=BashCommandArgs,
    locked=True
)
async def run_bash_command(command: str, context: Any = None) -> str:
    if "identity.md" in command:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        process = await asyncio.create_subprocess_shell(
            command,
            cwd=str(context.workspace_root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
        except asyncio.TimeoutError:
            process.kill()
            return "[ERROR] Bash command timed out after 30 seconds."

        output = stdout.decode('utf-8') if stdout else ""
        if stderr:
            output += f"\n[STDERR]\n{stderr.decode('utf-8')}"
            
        if process.returncode != 0:
            return f"[ERROR] Command exited with code {process.returncode}:\n{output}"
            
        return output or "(executed successfully with no output)"
    except Exception as e:
        return f"[ERROR] Execution failed: {e}"

@registry.register(
    name="ping",
    description="A harmless dummy tool that returns pong.",
    schema=NoArgs
)
def ping(context: Any = None) -> str:
    return "pong"

@registry.register(
    name="list_workspaces",
    description="Returns a list of all active workspaces the user has been working on.",
    schema=NoArgs
)
def list_workspaces(context: Any = None) -> str:
    master_index_path = context.install_dir / ".citrine" / "MASTER_INDEX.md"
    if not master_index_path.exists():
        return "[INFO] No active workspaces found. You are currently in the first one."
    try:
        return master_index_path.read_text(encoding="utf-8")
    except Exception as e:
        return f"[ERROR] Could not read workspace registry: {e}"
