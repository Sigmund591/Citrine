# Citrine
# tests/tools/conftest.py
# Purpose: Shared pytest fixtures for tests/tools/.
#
# Provides:
#   - workspace_context: a fresh WorkspaceContext bound to a temp workspace.
#     Constructing it rebinds the module-level singleton; the previous
#     executor is restored on teardown so test order doesn't matter.

from pathlib import Path

import pytest


@pytest.fixture
def workspace_context(tmp_path: Path):
    """Provide a fresh WorkspaceContext scoped to a temp workspace."""
    import src.tools.workspace_context as wc

    previous = wc._executor
    executor = wc.WorkspaceContext(tmp_path, tmp_path)
    yield executor
    wc._executor = previous
