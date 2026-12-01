# Citrine
# tests/tools/builtin/test_sys_ops.py
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tools.builtin.sys_ops import is_unshare_supported, run_python_snippet
from src.tools.workspace_context import WorkspaceContext


@pytest.fixture(autouse=True)
def setup_executor(tmp_path):
    # Initialize a temporary WorkspaceContext
    executor = WorkspaceContext(
        workspace_root=tmp_path,
        install_dir=tmp_path,
    )
    return executor


@pytest.mark.asyncio
async def test_is_unshare_supported_caching():
    from src.tools.builtin import sys_ops
    sys_ops._unshare_supported = None

    with patch("shutil.which", return_value="/usr/bin/unshare"), \
         patch("asyncio.create_subprocess_exec") as mock_exec:
        
        # Setup mock subprocess
        mock_proc = MagicMock()
        mock_proc.communicate = AsyncMock(return_value=(b"", b""))
        mock_proc.returncode = 0
        mock_exec.return_value = mock_proc

        # First call should run the subprocess check
        res1 = await is_unshare_supported()
        assert res1 is True
        assert mock_exec.call_count == 1

        # Second call should return cached value without running process
        res2 = await is_unshare_supported()
        assert res2 is True
        assert mock_exec.call_count == 1


@pytest.mark.asyncio
async def test_is_unshare_supported_no_executable():
    from src.tools.builtin import sys_ops
    sys_ops._unshare_supported = None

    with patch("shutil.which", return_value=None):
        res = await is_unshare_supported()
        assert res is False


@pytest.mark.asyncio
async def test_run_python_snippet_network_blocked():
    with patch("src.tools.builtin.sys_ops.is_unshare_supported", return_value=True), \
         patch("src.tools.builtin.sys_ops.citrine_config.get", return_value=True), \
         patch("src.tools.builtin.sys_ops.run_async_subprocess") as mock_run:
        
        mock_run.return_value = (0, "success", "")
        
        code = "print('hello')"
        _ = await run_python_snippet(code)
        
        # Verify run_async_subprocess was called with unshare prefix
        assert mock_run.call_count == 1
        args, kwargs = mock_run.call_args
        cmd = args[0]
        assert cmd[0] == "unshare"
        assert cmd[1] == "-rn"
        assert "python" in cmd[2]


@pytest.mark.asyncio
async def test_run_python_snippet_network_allowed_by_config():
    with patch("src.tools.builtin.sys_ops.is_unshare_supported", return_value=True), \
         patch("src.tools.builtin.sys_ops.citrine_config.get", return_value=False), \
         patch("src.tools.builtin.sys_ops.run_async_subprocess") as mock_run:
        
        mock_run.return_value = (0, "success", "")
        
        code = "print('hello')"
        _ = await run_python_snippet(code)
        
        # Verify run_async_subprocess was called without unshare prefix
        assert mock_run.call_count == 1
        args, kwargs = mock_run.call_args
        cmd = args[0]
        assert cmd[0] != "unshare"
        assert "python" in cmd[0]


@pytest.mark.asyncio
async def test_run_python_snippet_unshare_not_supported():
    with patch("src.tools.builtin.sys_ops.is_unshare_supported", return_value=False), \
         patch("src.tools.builtin.sys_ops.citrine_config.get", return_value=True), \
         patch("src.tools.builtin.sys_ops.logger.warning") as mock_warn, \
         patch("src.tools.builtin.sys_ops.run_async_subprocess") as mock_run:

        mock_run.return_value = (0, "success", "")

        code = "print('hello')"
        _ = await run_python_snippet(code)

        # Verify run_async_subprocess was called without unshare prefix and warning logged
        assert mock_run.call_count == 1
        args, kwargs = mock_run.call_args
        cmd = args[0]
        assert cmd[0] != "unshare"
        assert "python" in cmd[0]
        assert mock_warn.call_count == 1
        assert "without network isolation" in mock_warn.call_args[0][0]


def test_get_sanitized_env_strips_sensitive_keys(monkeypatch):
    from src.tools.builtin.sys_ops import get_sanitized_env

    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret123")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret456")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret789")
    monkeypatch.setenv("DATABASE_PASSWORD", "secret_pass")
    monkeypatch.setenv("CUSTOM_BEARER", "bearer_token")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@host/db")
    monkeypatch.setenv("REDIS_URL", "redis://:secret@cache:6379/0")
    monkeypatch.setenv("POSTGRES_CONNECTION_STRING", "Server=db;Password=sec;")
    monkeypatch.setenv("AWS_ENDPOINT", "https://s3.amazonaws.com?key=123")
    monkeypatch.setenv("CURL_CA_BUNDLE", "/etc/ssl/certs/ca-certificates.crt")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("USER", "testuser")

    clean = get_sanitized_env()

    assert "OPENAI_API_KEY" not in clean
    assert "ANTHROPIC_API_KEY" not in clean
    assert "GITHUB_TOKEN" not in clean
    assert "DATABASE_PASSWORD" not in clean
    assert "CUSTOM_BEARER" not in clean
    assert "DATABASE_URL" not in clean
    assert "REDIS_URL" not in clean
    assert "POSTGRES_CONNECTION_STRING" not in clean
    assert "AWS_ENDPOINT" not in clean
    assert clean["CURL_CA_BUNDLE"] == "/etc/ssl/certs/ca-certificates.crt"
    assert clean["PATH"] == "/usr/bin:/bin"
    assert clean["USER"] == "testuser"


@pytest.mark.asyncio
async def test_run_bash_command_passes_sanitized_env():
    from src.tools.builtin.sys_ops import run_bash_command

    with patch("src.tools.builtin.sys_ops.run_async_subprocess") as mock_run:
        mock_run.return_value = (0, "output", "")
        await run_bash_command("echo hello")

        assert mock_run.call_count == 1
        args, kwargs = mock_run.call_args
        assert "env" in kwargs
        assert isinstance(kwargs["env"], dict)
        # Verify sensitive keys are not in kwargs["env"]
        for key in kwargs["env"]:
            assert not any(s in key.upper() for s in ["KEY", "TOKEN", "SECRET", "PASSWORD"])


@pytest.mark.asyncio
async def test_run_bash_command_blocks_redirection_into_sensitive_dirs():
    from src.tools.builtin.sys_ops import run_bash_command

    for cmd in [
        "echo evil > .git/hooks/pre-commit",
        "cat exploit > .venv/bin/activate",
        "echo prompt > .citrine/prompts/test.md",
        "rm -rf .venv",
    ]:
        result = await run_bash_command(cmd)
        assert "[TOOL ERROR] Command blocked by security policy." in result


@pytest.mark.asyncio
async def test_is_unshare_supported_terminates_and_reaps_on_timeout():
    """is_unshare_supported timeout must kill the process group and reap the child process."""
    import os

    from src.tools.builtin import sys_ops

    sys_ops._unshare_supported = None

    mock_proc = MagicMock()
    mock_proc.pid = 888888
    mock_proc.returncode = None
    mock_proc.communicate = AsyncMock(side_effect=TimeoutError)
    mock_proc.wait = AsyncMock(return_value=-9)
    mock_proc.kill = MagicMock()

    with (
        patch("shutil.which", return_value="/usr/bin/unshare"),
        patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)),
        patch("os.killpg", side_effect=ProcessLookupError) as mock_killpg,
    ):
        res = await is_unshare_supported()

    assert res is False
    if os.name == "posix":
        mock_killpg.assert_called_once()
    mock_proc.wait.assert_awaited_once()
    sys_ops._unshare_supported = None



