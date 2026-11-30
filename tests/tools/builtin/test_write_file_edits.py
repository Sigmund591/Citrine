# Citrine
# tests/tools/builtin/test_write_file_edits.py
# Purpose: Unit tests for surgical edits and multi-edits in write_file.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.file_ops import EditOperation, write_file


def _make_executor(tmp_path):
    executor = MagicMock()
    executor.workspace_root = tmp_path
    executor.install_dir = tmp_path

    def _resolve(p):
        path_obj = (tmp_path / p).resolve()
        if not path_obj.exists():
            raise FileNotFoundError(f"File not found: {p}")
        return path_obj

    executor.resolve_file.side_effect = _resolve
    executor.resolve_for_write.side_effect = _resolve
    return executor


@pytest.mark.asyncio
async def test_write_file_multiple_edits_success(tmp_path):
    """Test applying multiple edits to a single file atomically via write_file."""
    executor = _make_executor(tmp_path)
    file_path = tmp_path / "code.py"
    file_path.write_text(
        "def foo():\n    return 1\n\ndef bar():\n    return 2\n",
        encoding="utf-8",
    )

    edits = [
        EditOperation(old_str="return 1", new_str="return 100"),
        EditOperation(old_str="return 2", new_str="return 200"),
    ]

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(path="code.py", edits=edits)

    assert "[SYSTEM SUCCESS]" in result
    assert "Applied 2 edit(s)" in result
    assert "```diff" in result

    # Verify content on disk
    updated_content = file_path.read_text(encoding="utf-8")
    assert "return 100" in updated_content
    assert "return 200" in updated_content
    assert "return 1\n" not in updated_content


@pytest.mark.asyncio
async def test_write_file_single_target_edit_success(tmp_path):
    """Test applying a single targeted edit via target and content."""
    executor = _make_executor(tmp_path)
    file_path = tmp_path / "code.py"
    file_path.write_text(
        "def foo():\n    return 1\n",
        encoding="utf-8",
    )

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(path="code.py", target="return 1", content="return 42")

    assert "[SYSTEM SUCCESS]" in result
    assert "Applied edit to code.py" in result
    assert "```diff" in result

    updated_content = file_path.read_text(encoding="utf-8")
    assert "return 42" in updated_content
    assert "return 1" not in updated_content


@pytest.mark.asyncio
async def test_write_file_atomic_rollback_on_missing(tmp_path):
    """Test that if any edit fails (old_str not found), none are applied."""
    executor = _make_executor(tmp_path)
    file_path = tmp_path / "code.py"
    initial_content = "def foo():\n    return 1\n\ndef bar():\n    return 2\n"
    file_path.write_text(initial_content, encoding="utf-8")

    edits = [
        EditOperation(old_str="return 1", new_str="return 100"),
        EditOperation(old_str="non_existent_text", new_str="return 999"),
    ]

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(path="code.py", edits=edits)

    assert "[ERROR]" in result
    assert "Edit #2 failed" in result
    assert "No edits were applied" in result

    # File must be untouched
    assert file_path.read_text(encoding="utf-8") == initial_content


@pytest.mark.asyncio
async def test_write_file_atomic_rollback_on_ambiguous(tmp_path):
    """Test that if any edit matches multiple times, all edits are aborted."""
    executor = _make_executor(tmp_path)
    file_path = tmp_path / "code.py"
    initial_content = "val = 1\nval = 1\n"
    file_path.write_text(initial_content, encoding="utf-8")

    edits = [
        EditOperation(old_str="val = 1", new_str="val = 2"),
    ]

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        result = await write_file(path="code.py", edits=edits)

    assert "[ERROR]" in result
    assert "Ambiguous match" in result
    assert "No edits were applied" in result
    assert file_path.read_text(encoding="utf-8") == initial_content


@pytest.mark.asyncio
async def test_write_file_empty_edits(tmp_path):
    """Test empty edits list returns an error."""
    result = await write_file(path="code.py", edits=[])
    assert "[ERROR]" in result
    assert "'edits' list must not be empty" in result


@pytest.mark.asyncio
async def test_write_file_blocks_read_only_and_system_prompts(tmp_path):
    """Test that write_file in edit mode protects AGENTS.md and system prompts."""
    executor = _make_executor(tmp_path)
    (tmp_path / "AGENTS.md").write_text("rules", encoding="utf-8")
    (tmp_path / "identity.md").write_text("system", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        r1 = await write_file(
            path="AGENTS.md",
            edits=[EditOperation(old_str="rules", new_str="new rules")],
        )
        assert "read-only" in r1

        r2 = await write_file(
            path="identity.md",
            edits=[EditOperation(old_str="system", new_str="new system")],
        )
        assert "system prompt" in r2.lower()


def test_preview_file_operation_rejects_empty_target_string(tmp_path):
    """preview_file_operation must treat target='' as an invalid empty edit target rather than a full overwrite."""
    from src.tools.builtin.file_ops import preview_file_operation

    executor = _make_executor(tmp_path)
    target_file = tmp_path / "existing.py"
    target_file.write_text("line1 = 1\nline2 = 2\n", encoding="utf-8")

    with patch("src.tools.builtin.file_ops.get_executor", return_value=executor):
        diff, err = preview_file_operation(
            "write_file",
            {"path": "existing.py", "content": "replacement = 3\n", "target": ""},
        )

    assert diff is None
    assert err is not None
    assert "cannot be empty" in err

