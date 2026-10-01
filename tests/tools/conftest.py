# Citrine v0.5.0
# tests/tools/conftest.py
# Purpose: Shared pytest fixtures for tests/tools/.
#
# Provides:
#   - tool_executor: a fresh ToolExecutor bound to a temp workspace.
#     Constructing it rebinds the module-level singleton; the previous
#     executor is restored on teardown so test order doesn't matter.

from pathlib import Path

import pytest


@pytest.fixture
def tool_executor(tmp_path: Path):
    """Provide a fresh ToolExecutor scoped to a temp workspace."""
    import src.tools.workspace_context as wc

    previous = wc._executor
    executor = wc.ToolExecutor(tmp_path, tmp_path)
    yield executor
    wc._executor = previous
