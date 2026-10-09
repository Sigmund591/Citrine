# Citrine
# src/tools/builtin/sys_ops.py
# Purpose: Built-in tools for system operations.
# Primary: run_python_snippet, get_env, run_bash_command.

import ast
import asyncio
import logging
import os
import sys
import tempfile
from typing import Annotated

from pydantic import Field

logger = logging.getLogger("citrine.tools.sys_ops")

from src.core import config as citrine_config
from src.core.paths import get_citrine_dir
from src.tools.registry import toolbox
from src.tools.subprocess_utils import run_async_subprocess
from src.tools.workspace_context import get_executor


def _is_print_only_script(code: str) -> bool:
    """Detect scripts that are just print() calls with static string literals.

    Returns True if ≥80% of the script's meaningful statements are print()
    calls whose arguments are exclusively string constants (i.e. no variables,
    no f-strings with expressions, no computation).  Bare string expressions
    (docstrings used as comments) are ignored.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False  # Let the actual execution surface the error

    total_stmts = 0
    print_literal_stmts = 0

    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        # Skip module-level docstrings / bare string expressions
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        # Skip import statements — they're boilerplate, not computation
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue

        total_stmts += 1

        # Check: is this `print(...)` where all args are string constants?
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "print"
        ):
            all_literal = all(
                isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                for arg in node.value.args
            ) and not node.value.keywords
            if all_literal:
                print_literal_stmts += 1

    # Need at least 2 statements to avoid false positives on tiny scripts
    if total_stmts < 2:
        return False

    return (print_literal_stmts / total_stmts) >= 0.8


_unshare_supported = None


async def is_unshare_supported() -> bool:
    """Check if 'unshare -rn' is supported on this system for network sandboxing."""
    global _unshare_supported
    if _unshare_supported is not None:
        return _unshare_supported

    import shutil
    unshare_path = shutil.which("unshare")
    if not unshare_path:
        _unshare_supported = False
        return False

    try:
        # Run a quick check command to see if 'unshare -rn' works
        process = await asyncio.create_subprocess_exec(
            "unshare", "-rn", "true",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(process.communicate(), timeout=2.0)
        _unshare_supported = (process.returncode == 0)
    except Exception:
        _unshare_supported = False

    return _unshare_supported


SAFE_ENV_KEYS = {
    "PATH",
    "PYTHONPATH",
    "LD_LIBRARY_PATH",
    "MANPATH",
    "INFOPATH",
    "CLASSPATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TERM",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "PWD",
    "OLDPWD",
    "SHLVL",
    "_",
    "VIRTUAL_ENV",
}

SENSITIVE_ENV_PATTERNS = (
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
    "DSN",
    "WEBHOOK",
    "ENDPOINT",
    "CONNECTION",
)


def _is_sensitive_env_key(key: str) -> bool:
    upper = key.upper()
    if upper in SAFE_ENV_KEYS:
        return False
    if any(s in upper for s in SENSITIVE_ENV_PATTERNS):
        return True
    parts = upper.split("_")
    if "PAT" in parts or (upper.startswith("PAT") and not upper.startswith("PATH")):
        return True
    if "URL" in parts or "URI" in parts:
        return True
    return False


def get_sanitized_env() -> dict[str, str]:
    """Return a copy of os.environ with sensitive credential keys stripped out.

    NOTE ON PROCESS ISOLATION:
    This environment sanitization provides credential minimization against accidental
    leakage (e.g. into subprocess stdout/stderr or debug logs). It does NOT constitute
    a process isolation boundary against adversarial execution. Unprivileged processes
    running under the same host UID on Linux retain access to parent/sibling process
    memory and environment via /proc/<pid>/environ unless strict kernel namespaces or
    container isolation are enforced. Host system execution via `run_bash_command` and
    `run_python_snippet` is therefore fundamentally governed by Citrine's Human-in-the-Loop
    (HITL) approval gate rather than environment sanitization alone.
    """
    return {
        k: v
        for k, v in os.environ.items()
        if not _is_sensitive_env_key(k)
    }


@toolbox.tool(
    name="run_python_snippet",
    description="Execute Python code in the workspace with network isolation (when supported) and sanitized environment.",
)
async def run_python_snippet(
    code: Annotated[str, Field(description="Python code to execute in the workspace.")],
) -> str:
    if "identity.md" in code:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."

    # ── Print-only script interceptor ──────────────────────────────
    # Detects scripts whose only purpose is to print() pre-written text
    # (essays, explanations, formatted responses) and redirects the model
    # to use final_answer instead of wasting a tool call + subprocess.
    if _is_print_only_script(code):
        return (
            "[SYSTEM NOTICE] This script only contains print() statements with static text. "
            "Do NOT use run_python_snippet as a text rendering engine. "
            "Use the `final_answer` tool to deliver your answer directly."
        )
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(code)
            temp_path = f.name

        try:
            cmd = [sys.executable, "-I", temp_path]
            if citrine_config.get("agent.block_python_network", True):
                if await is_unshare_supported():
                    cmd = ["unshare", "-rn"] + cmd
                else:
                    logger.warning(
                        "agent.block_python_network is enabled, but 'unshare' is not supported "
                        "on this platform. Python snippet running without network isolation."
                    )

            returncode, stdout, stderr = await run_async_subprocess(
                cmd,
                cwd=str(get_executor().workspace_root),
                timeout=10,
                is_shell=False,
                env=get_sanitized_env(),
            )
        except TimeoutError:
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


@toolbox.tool(
    name="get_env", description="Get all environment variables visible to the sandbox."
)
async def get_env() -> str:
    def _blocking_io():
        env_vars = []
        for k, v in os.environ.items():
            if _is_sensitive_env_key(k):
                env_vars.append(f"{k}=***MASKED***")
            else:
                env_vars.append(f"{k}={v}")
        return "\n".join(env_vars)

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="run_bash_command",
    description="Execute a bash command in the workspace (e.g., pytest). 30s timeout.",
)
async def run_bash_command(
    command: Annotated[
        str,
        Field(description="The bash command to run."),
    ],
) -> str:
    if "identity.md" in command:
        return "[SYSTEM NOTICE] This system prompt is locked and cannot be edited."

    import re
    # NOTE ON COMMAND FILTERING:
    # This regex blocklist is an advisory soft guard designed to catch accidental model slips
    # (such as unintended rm -rf or modifying repository venvs/prompts).
    # It is NOT an adversarial security sandbox, as shell syntax trivially allows syntactic
    # obfuscation. The true containment boundary for bash commands is the Human-in-the-Loop (HITL) approval gate.
    forbidden_patterns = [
        r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*\b",
        r"\brm\b.*\.git\b",
        r"\brm\b.*\.citrine\b",
        r"\brm\b.*\.venv\b",
        r">\s*.*\.git\b",
        r">\s*.*\.citrine\b",
        r">\s*.*\.venv\b",
        r"\bsudo\b",
        r"\bmkfs\b",
        r"\bchown\b",
        r"\bchmod\b",
    ]
    if any(re.search(pat, command) for pat in forbidden_patterns):
        return "[TOOL ERROR] Command blocked by security policy."
    try:
        try:
            # Bash commands execute directly on the host under the user's UID.
            # get_sanitized_env() is used to prevent accidental token inheritance,
            # but does not isolate the process tree (e.g. /proc/$PPID inspection).
            # The true security containment boundary is the Human-in-the-Loop (HITL) approval gate.
            workspace = get_executor().workspace_root
            if (workspace / ".venv" / "bin" / "activate").exists():
                command = f"source .venv/bin/activate && {command}"
            elif (workspace / "venv" / "bin" / "activate").exists():
                command = f"source venv/bin/activate && {command}"

            returncode, stdout, stderr = await run_async_subprocess(
                command,
                cwd=str(workspace),
                timeout=30,
                is_shell=True,
                env=get_sanitized_env(),
            )
        except TimeoutError:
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


@toolbox.tool(
    name="list_workspaces",
    description="Returns a list of all active workspaces the user has been working on.",
)
async def list_workspaces() -> str:
    def _blocking_io():
        master_index_path = get_citrine_dir(get_executor().install_dir) / "MASTER_INDEX.md"
        if not master_index_path.exists():
            return "[INFO] No active workspaces found. You are currently in the first one."
        try:
            return master_index_path.read_text(encoding="utf-8")
        except Exception as e:
            return f"[ERROR] Could not read workspace registry: {e}"

    return await asyncio.to_thread(_blocking_io)


@toolbox.tool(
    name="final_answer",
    description="Deliver your final response exclusively through this tool.",
)
def final_answer(
    content: Annotated[
        str, Field(description="The complete, final markdown response to show the human.")
    ],
    next_steps: Annotated[
        list[str], Field(
            default_factory=list,
            description="Actionable next steps rendered as UI buttons. Leave empty if none. Omit mention of them in content."
        )
    ]
) -> str:
    """This function is an intercept target; it will be caught by the ReAct loop."""
    return "SUCCESS"
