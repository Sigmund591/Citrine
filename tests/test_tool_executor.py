# Citrine v0.0.8
# tests/test_tool_executor.py
# Version: 1
# Purpose: Verifies ToolRegistry path confinement, allowlist enforcement, and output caps.

import pytest
from src.tools.tool_executor import ToolRegistry


@pytest.fixture
def workspace(tmp_path):
    """Creates a minimal workspace tree and returns a ToolRegistry rooted there."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.txt").write_text("some notes", encoding="utf-8")
    (tmp_path / "data.txt").write_text("A" * 5000, encoding="utf-8")
    from src.tools.tool_executor import ToolExecutor, registry
    executor = ToolExecutor(tmp_path, tmp_path)
    registry.context = executor
    registry.discover_builtin_tools()
    return registry


# ---------------------------------------------------------------------------
# read_file
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_read_file_success(workspace):
    result = await workspace.dispatch("read_file", {"path": "src/main.py"})
    assert "print('hello')" in result


@pytest.mark.asyncio
async def test_read_file_not_found(workspace):
    result = await workspace.dispatch("read_file", {"path": "nonexistent.py"})
    assert result.startswith("[ERROR]")


@pytest.mark.asyncio
async def test_read_file_path_traversal_denied(workspace):
    result = await workspace.dispatch("read_file", {"path": "../../../etc/passwd"})
    assert result.startswith("[ERROR]")
    assert "traversal" in result.lower()


@pytest.mark.asyncio
async def test_read_file_empty_path_denied(workspace):
    result = await workspace.dispatch("read_file", {"path": ""})
    assert "ERROR" in result


# ---------------------------------------------------------------------------
# list_dir
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_dir_success(workspace):
    result = await workspace.dispatch("list_dir", {"path": "src"})
    assert "main.py" in result


@pytest.mark.asyncio
async def test_list_dir_marks_subdirs_with_slash(workspace, tmp_path):
    (tmp_path / "subdir").mkdir()
    result = await workspace.dispatch("list_dir", {"path": "."})
    assert "subdir/" in result


@pytest.mark.asyncio
async def test_list_dir_not_a_directory(workspace):
    result = await workspace.dispatch("list_dir", {"path": "src/main.py"})
    assert result.startswith("[ERROR]")


@pytest.mark.asyncio
async def test_list_dir_path_traversal_denied(workspace):
    result = await workspace.dispatch("list_dir", {"path": "../../"})
    assert result.startswith("[ERROR]")


# ---------------------------------------------------------------------------
# grep
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_grep_finds_pattern(workspace):
    result = await workspace.dispatch("grep", {"pattern": "hello", "path": "src"})
    assert "main.py" in result


@pytest.mark.asyncio
async def test_grep_no_matches(workspace):
    result = await workspace.dispatch("grep", {"pattern": "ZZZNOMATCH", "path": "src"})
    assert "no matches" in result or result.strip() == ""


@pytest.mark.asyncio
async def test_grep_empty_pattern_returns_error(workspace):
    result = await workspace.dispatch("grep", {"pattern": "", "path": "src"})
    assert "ERROR" in result


@pytest.mark.asyncio
async def test_grep_path_traversal_denied(workspace):
    result = await workspace.dispatch("grep", {"pattern": "root", "path": "../../etc"})
    assert result.startswith("[ERROR]")


# ---------------------------------------------------------------------------
# find
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_find_matches_glob(workspace):
    result = await workspace.dispatch("find", {"pattern": "*.py", "directory": "."})
    assert "main.py" in result


@pytest.mark.asyncio
async def test_find_no_matches(workspace):
    result = await workspace.dispatch("find", {"pattern": "*.rs", "directory": "."})
    assert "no files matched" in result


@pytest.mark.asyncio
async def test_find_directory_not_found(workspace):
    result = await workspace.dispatch("find", {"pattern": "*.py", "directory": "ghost"})
    assert result.startswith("[ERROR]")





# ---------------------------------------------------------------------------
# Allowlist enforcement
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_disallowed_tool_raises_value_error(workspace):
    result = await workspace.dispatch("run_shell", {"cmd": "ls"})
    assert "ERROR" in result


@pytest.mark.asyncio
async def test_get_tool_schemas_returns_all_tools(workspace):
    schemas = workspace.get_litellm_tools()
    # run_python_snippet is locked, so it should NOT be returned by default
    assert not any(s["function"]["name"] == "run_python_snippet" for s in schemas)
    assert any(s["function"]["name"] == "read_file" for s in schemas)
    assert any(s["function"]["name"] == "list_skills" for s in schemas)


if __name__ == "__main__":
    pytest.main(["-v", __file__])
