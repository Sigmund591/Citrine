# Citrine v0.0.1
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
from pathlib import Path

class RunPythonArgs(BaseModel):
    code: str = Field(..., min_length=1, description="Python code to execute in the sandbox.")

@registry.register(
    name="run_python_snippet",
    description="Execute arbitrary Python code in a sandboxed environment.",
    schema=RunPythonArgs
)
def run_python_snippet(code: str, context: Any = None) -> str:
    if "identity.md" in code or "soul.md" in code:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    temp_path = None
    try:
        sandbox_preamble = """\
import sys
def _hook(e, a):
if e in ('os.system', 'os.exec', 'os.posix_spawn', 'subprocess.Popen') or (e == 'open' and len(a) > 1 and any(m in a[1] for m in 'wa+')):
    raise PermissionError(f"Sandbox violation: {e} is disabled.")
sys.addaudithook(_hook)
"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
            f.write(sandbox_preamble + code)
            temp_path = f.name

        result = subprocess.run(
            [sys.executable, "-I", temp_path],
            cwd=str(context.workspace_root),
            capture_output=True, text=True, timeout=10, shell=False,
        )

        output = result.stdout
        if result.stderr:
            if output:
                output += "\n"
            output += f"[STDERR]\n{result.stderr}"

        if result.returncode != 0:
            return context._cap(f"[ERROR] Script exited with code {result.returncode}:\n{output}")

        return context._cap(output or "(executed successfully with no output)")
    except subprocess.TimeoutExpired:
        return "[ERROR] Python snippet execution timed out after 10 seconds."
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
    return context._cap("\n".join(env_vars))

class BashCommandArgs(BaseModel):
    command: str = Field(..., min_length=1, description="The bash command to run (e.g., 'pytest', 'npm run build').")

@registry.register(
    name="run_bash_command",
    description="Execute a bash command in the workspace (e.g., pytest). 30s timeout.",
    schema=BashCommandArgs
)
def run_bash_command(command: str, context: Any = None) -> str:
    if "identity.md" in command or "soul.md" in command:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."
    try:
        result = subprocess.run(command, shell=True, cwd=str(context.workspace_root), capture_output=True, text=True, timeout=30)
        output = result.stdout
        if result.stderr:
            output += f"\n[STDERR]\n{result.stderr}"
        if result.returncode != 0:
            return context._cap(f"[ERROR] Command exited with code {result.returncode}:\n{output}")
        return context._cap(output or "(executed successfully with no output)")
    except subprocess.TimeoutExpired:
        return "[ERROR] Bash command timed out after 30 seconds."
    except Exception as e:
        return f"[ERROR] Execution failed: {e}"

@registry.register(
    name="ping",
    description="A harmless dummy tool that returns pong.",
    schema=NoArgs
)
def ping(context: Any = None) -> str:
    return "pong"
