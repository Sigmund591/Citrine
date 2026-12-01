# Citrine
# tests/tools/test_subprocess_utils.py
# Purpose: Regression tests for async subprocess timeout, cancellation,
#          POSIX process-group cleanup, and process reaping.

import asyncio
import os
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tools.subprocess_utils import run_async_subprocess


def _is_pid_alive(pid: int) -> bool:
    """Return True if `pid` is still running (excludes already-terminated zombies)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.exists():
        try:
            stat = stat_path.read_text(encoding="utf-8")
            after_comm = stat.rsplit(")", 1)[-1].lstrip()
            if after_comm.startswith(("Z", "X")):
                return False
        except OSError:
            return False
    return True


async def _wait_for_pid_file(pid_file: Path, timeout: float = 2.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_file.exists():
            text = pid_file.read_text(encoding="utf-8").strip()
            if text.isdigit():
                return int(text)
        await asyncio.sleep(0.02)
    raise AssertionError(f"Timed out waiting for PID file {pid_file}")


async def _wait_for_pid_exit(pid: int, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_pid_alive(pid):
            return True
        await asyncio.sleep(0.02)
    return not _is_pid_alive(pid)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups only")
@pytest.mark.asyncio
async def test_timeout_kills_shell_child_process_group(tmp_path: Path):
    """Timing out an is_shell=True command must kill spawned child processes too."""
    pid_file = tmp_path / "child.pid"
    cmd = f"sleep 30 & echo $! > {pid_file}; wait"

    with pytest.raises(TimeoutError):
        await run_async_subprocess(cmd, cwd=str(tmp_path), timeout=0.3, is_shell=True)

    child_pid = int(pid_file.read_text(encoding="utf-8").strip())
    assert await _wait_for_pid_exit(child_pid), f"Orphaned shell child PID {child_pid} still alive"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups only")
@pytest.mark.asyncio
async def test_timeout_kills_exec_descendant_process_group(tmp_path: Path):
    """Timing out an is_shell=False command (e.g. unshare wrapper) must kill descendants."""
    pid_file = tmp_path / "grandchild.pid"
    script = (
        "import pathlib, subprocess, sys, time; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid)); "
        "time.sleep(30)"
    )

    with pytest.raises(TimeoutError):
        await run_async_subprocess(
            [sys.executable, "-c", script],
            cwd=str(tmp_path),
            timeout=0.5,
            is_shell=False,
        )

    grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())
    assert await _wait_for_pid_exit(grandchild_pid), (
        f"Orphaned exec descendant PID {grandchild_pid} still alive"
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups only")
@pytest.mark.asyncio
async def test_cancellation_kills_process_group_and_reaps(tmp_path: Path):
    """Cancelling a running subprocess task must terminate its process group."""
    pid_file = tmp_path / "cancel_child.pid"
    cmd = f"sleep 30 & echo $! > {pid_file}; wait"

    task = asyncio.create_task(
        run_async_subprocess(cmd, cwd=str(tmp_path), timeout=30, is_shell=True)
    )
    child_pid = await _wait_for_pid_file(pid_file)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await _wait_for_pid_exit(child_pid), (
        f"Child PID {child_pid} survived task cancellation"
    )


@pytest.mark.asyncio
async def test_timeout_reaps_process_with_wait():
    """Timeout cleanup must always await process.wait() to prevent zombies."""
    mock_proc = MagicMock()
    mock_proc.pid = 999999
    mock_proc.returncode = None
    mock_proc.communicate = AsyncMock(side_effect=TimeoutError)
    mock_proc.wait = AsyncMock(return_value=-9)
    mock_proc.kill = MagicMock()

    with (
        patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)),
        patch("os.killpg", side_effect=ProcessLookupError) as mock_killpg,
        pytest.raises(TimeoutError),
    ):
        await run_async_subprocess(["sleep", "10"], timeout=0.1, is_shell=False)

    if os.name == "posix":
        mock_killpg.assert_called_once()
    mock_proc.wait.assert_awaited_once()


@pytest.mark.asyncio
async def test_type_validation():
    with pytest.raises(TypeError):
        await run_async_subprocess(["echo", "hi"], is_shell=True)
    with pytest.raises(TypeError):
        await run_async_subprocess("echo hi", is_shell=False)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups only")
@pytest.mark.asyncio
async def test_timeout_kills_background_child_after_shell_leader_exits(tmp_path: Path):
    """Timing out after the shell leader exits early must still kill background descendants."""
    pid_file = tmp_path / "bg_orphan.pid"
    cmd = f"sleep 30 & echo $! > {pid_file}; exit 0"

    with pytest.raises(TimeoutError):
        await run_async_subprocess(cmd, cwd=str(tmp_path), timeout=0.3, is_shell=True)

    bg_pid = await _wait_for_pid_file(pid_file)
    assert await _wait_for_pid_exit(bg_pid), (
        f"Orphaned background PID {bg_pid} survived after shell leader exited"
    )
