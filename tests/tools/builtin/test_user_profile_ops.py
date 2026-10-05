# Citrine
# tests/tools/builtin/test_user_profile_ops.py
# Purpose: Unit tests for the unified manage_user_profile tool (add/replace/remove).

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.user_profile_ops import manage_user_profile


def _make_executor(tmp_path):
    executor = MagicMock()
    executor.workspace_root = tmp_path
    executor.install_dir = tmp_path
    return executor


@pytest.mark.asyncio
async def test_add_user_profile_fact(tmp_path):
    """Test adding a new fact to USER.md."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        res = await manage_user_profile(action="add", fact="User prefers pytest over unittest.")

    assert "SUCCESS" in res
    user_md = tmp_path / ".citrine" / "memory" / "USER.md"
    assert user_md.exists()
    assert "User prefers pytest over unittest." in user_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_replace_user_profile_fact(tmp_path):
    """Test replacing an existing fact in USER.md."""
    executor = _make_executor(tmp_path)
    user_md = tmp_path / ".citrine" / "memory" / "USER.md"
    user_md.parent.mkdir(parents=True, exist_ok=True)
    user_md.write_text("User likes dark mode.\n\nUser prefers vim.", encoding="utf-8")

    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        res = await manage_user_profile(
            action="replace",
            old_text="dark mode",
            new_fact="User likes high-contrast dark mode.",
        )

    assert "SUCCESS" in res
    content = user_md.read_text(encoding="utf-8")
    assert "User likes high-contrast dark mode." in content
    assert "User likes dark mode." not in content
    assert "User prefers vim." in content


@pytest.mark.asyncio
async def test_remove_user_profile_fact(tmp_path):
    """Test removing an existing fact from USER.md."""
    executor = _make_executor(tmp_path)
    user_md = tmp_path / ".citrine" / "memory" / "USER.md"
    user_md.parent.mkdir(parents=True, exist_ok=True)
    user_md.write_text("User likes dark mode.\n\nUser prefers vim.", encoding="utf-8")

    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        res = await manage_user_profile(action="remove", old_text="prefers vim")

    assert "SUCCESS" in res
    content = user_md.read_text(encoding="utf-8")
    assert "User prefers vim." not in content
    assert "User likes dark mode." in content


@pytest.mark.asyncio
async def test_replace_ambiguous_fact_fails(tmp_path):
    """Test replace fails if multiple entries match the old_text."""
    executor = _make_executor(tmp_path)
    user_md = tmp_path / ".citrine" / "memory" / "USER.md"
    user_md.parent.mkdir(parents=True, exist_ok=True)
    user_md.write_text("User prefers tabs.\n\nUser prefers python.", encoding="utf-8")

    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        res = await manage_user_profile(
            action="replace",
            old_text="User prefers",
            new_fact="User prefers spaces.",
        )

    assert "[ERROR]" in res
    assert "Ambiguous" in res


@pytest.mark.asyncio
async def test_multiline_fact_preservation_and_mutation(tmp_path):
    """Test multi-line facts with sub-bullets are preserved as single entries and matchable."""
    executor = _make_executor(tmp_path)
    user_md = tmp_path / ".citrine" / "memory" / "USER.md"

    multiline_fact = "Coding Standards:\n- Always run pytest\n- Never skip linting"
    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        # 1. Add multiline fact
        res_add = await manage_user_profile(action="add", fact=multiline_fact)
        assert "SUCCESS" in res_add

        # 2. Verify on disk
        content = user_md.read_text(encoding="utf-8")
        assert multiline_fact in content

        # 3. Replace using multiline old_text
        res_rep = await manage_user_profile(
            action="replace",
            old_text="Coding Standards:\n- Always run pytest",
            new_fact="Coding Standards:\n- Always run pytest with -v\n- Never skip linting",
        )
        assert "SUCCESS" in res_rep
        content_rep = user_md.read_text(encoding="utf-8")
        assert "pytest with -v" in content_rep
        assert "Coding Standards:\n- Always run pytest\n" not in content_rep

        # 4. Remove using substring
        res_rem = await manage_user_profile(action="remove", old_text="Coding Standards")
        assert "SUCCESS" in res_rem
        assert user_md.read_text(encoding="utf-8").strip() == ""


@pytest.mark.asyncio
async def test_invalid_action_rejected(tmp_path):
    """Test that an unknown action returns an error without touching disk."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        res = await manage_user_profile(action="purge", fact="x")
    assert "[ERROR]" in res
    assert "Invalid action" in res


@pytest.mark.asyncio
async def test_missing_required_args(tmp_path):
    """Test that missing required args for each action return errors."""
    executor = _make_executor(tmp_path)
    with patch("src.tools.builtin.user_profile_ops.get_executor", return_value=executor):
        assert "[ERROR]" in await manage_user_profile(action="add")
        assert "[ERROR]" in await manage_user_profile(action="replace", old_text="x")
        assert "[ERROR]" in await manage_user_profile(action="replace", new_fact="x")
        assert "[ERROR]" in await manage_user_profile(action="remove")
