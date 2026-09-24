# Citrine v0.3.0
# src/tools/subprocess_utils.py
# Purpose: Provides utilities for running subprocesses asynchronously with timeout handling, supporting both shell and non-shell execution.

import asyncio


async def run_async_subprocess(
    cmd: str | list[str],
    cwd: str | None = None,
    timeout: int = 10,
    is_shell: bool = False,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """
    Executes a subprocess asynchronously with a timeout.
    Returns a tuple of (returncode, stdout_str, stderr_str).
    Raises asyncio.TimeoutError if the timeout is reached.
    """
    if is_shell:
        if not isinstance(cmd, str):
            raise TypeError("cmd must be a string if is_shell is True")
        process = await asyncio.create_subprocess_shell(
            cmd, cwd=cwd, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    else:
        if not isinstance(cmd, (list, tuple)):
            raise TypeError("cmd must be a list or tuple if is_shell is False")
        process = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        raise

    out_str = stdout.decode("utf-8", errors="replace") if stdout else ""
    err_str = stderr.decode("utf-8", errors="replace") if stderr else ""

    return (
        process.returncode if process.returncode is not None else -1,
        out_str,
        err_str,
    )
