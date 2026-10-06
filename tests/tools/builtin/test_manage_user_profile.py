# Citrine
# tests/tools/builtin/test_manage_user_profile.py
# Purpose: Regression tests for manage_user_profile whitespace handling.

import pytest

from src.tools.builtin.user_profile_ops import manage_user_profile


@pytest.fixture
def user_profile(tmp_path, monkeypatch):
    """Point USER.md at a temp file."""
    from src.tools import workspace_context as wc
    from src.tools.builtin import user_profile_ops

    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    user_md = memory_dir / "USER.md"
    user_md.write_text("", encoding="utf-8")

    monkeypatch.setattr(user_profile_ops, "get_memory_dir", lambda _root: memory_dir)

    previous = wc._executor
    wc.WorkspaceContext(tmp_path, tmp_path)
    yield user_md
    wc._executor = previous


@pytest.mark.asyncio
async def test_add_whitespace_only_fact_rejected(user_profile):
    """Whitespace-only 'fact' must be rejected, not silently appended as empty entry."""
    result = await manage_user_profile(action="add", fact="   ")
    assert "[ERROR]" in result
    assert user_profile.read_text(encoding="utf-8").strip() == ""


@pytest.mark.asyncio
async def test_add_valid_fact_works(user_profile):
    """Sanity check: a real fact still appends correctly."""
    result = await manage_user_profile(action="add", fact="User prefers dark mode")
    assert "[SYSTEM SUCCESS]" in result
    assert "User prefers dark mode" in user_profile.read_text(encoding="utf-8")
