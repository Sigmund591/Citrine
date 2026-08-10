# Citrine v0.2.0
# tests/tools/builtin/test_sys_ops.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.tools.builtin.sys_ops import run_python_snippet, is_unshare_supported
from src.tools.tool_executor import ToolExecutor


@pytest.fixture(autouse=True)
def setup_executor(tmp_path):
    # Provide a mock kernel since it's now required
    mock_kernel = MagicMock()
    mock_kernel.config = {"citrine_model": "test-model"}
    
    # Initialize a temporary ToolExecutor
    executor = ToolExecutor(
        workspace_root=tmp_path,
        install_dir=tmp_path,
        kernel=mock_kernel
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
        res = await run_python_snippet(code)
        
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
        res = await run_python_snippet(code)
        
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
         patch("src.tools.builtin.sys_ops.run_async_subprocess") as mock_run:
        
        mock_run.return_value = (0, "success", "")
        
        code = "print('hello')"
        res = await run_python_snippet(code)
        
        # Verify run_async_subprocess was called without unshare prefix
        assert mock_run.call_count == 1
        args, kwargs = mock_run.call_args
        cmd = args[0]
        assert cmd[0] != "unshare"
        assert "python" in cmd[0]
