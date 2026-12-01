# Citrine
# src/tools/subprocess_utils.py
# Purpose: Single source of truth for async subprocess execution with timeout,
#          cancellation cleanup, POSIX process-group termination, and reaping.

import asyncio
import os
import signal


async def _terminate_and_reap(
    process: asyncio.subprocess.Process,
    *,
    process_group: bool,
) -> None:
    """Force-terminate a subprocess (and its POSIX process group) and reap it."""
    killed = False
    if process_group and os.name == "posix" and isinstance(process.pid, int) and process.pid > 0:
        # Always signal the process group even if the session leader already exited,
        # because background children can keep stdout/stderr pipes open and survive.
        try:
            os.killpg(process.pid, signal.SIGKILL)
            killed = True
        except ProcessLookupError:
            killed = True
        except OSError:
            killed = False
    if not killed and process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    try:
        await process.wait()
    except ProcessLookupError:
        pass


async def run_async_subprocess(
    cmd: str | list[str],
    cwd: str | None = None,
    timeout: int | float = 10,
    is_shell: bool = False,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Execute a subprocess asynchronously with timeout and process-tree cleanup.

    On POSIX, spawns the child in a new session so timeouts and cancellations
    terminate the entire process group (shell children and `unshare` descendants)
    and reap the exited process.

    Args:
        cmd: Shell command string when `is_shell=True`, or argv sequence otherwise.
        cwd: Optional working directory.
        timeout: Seconds before killing the process group and raising `TimeoutError`.
        is_shell: Run via system shell when True, or directly via exec when False.
        env: Optional environment mapping.

    Returns:
        Tuple of `(returncode, stdout_str, stderr_str)`.

    Raises:
        TypeError: If `cmd` type does not match `is_shell`.
        TimeoutError: If the subprocess does not exit within `timeout` seconds.
    """
    use_new_session = os.name == "posix"
    if is_shell:
        if not isinstance(cmd, str):
            raise TypeError("cmd must be a string if is_shell is True")
        process = await asyncio.create_subprocess_shell(
            cmd,
            cwd=cwd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=use_new_session,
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
            start_new_session=use_new_session,
        )

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except (TimeoutError, asyncio.CancelledError):
        await _terminate_and_reap(process, process_group=use_new_session)
        raise

    out_str = stdout.decode("utf-8", errors="replace") if stdout else ""
    err_str = stderr.decode("utf-8", errors="replace") if stderr else ""

    return (
        process.returncode if process.returncode is not None else -1,
        out_str,
        err_str,
    )
