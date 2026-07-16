# Citrine v0.2.0
# tests/tools/conftest.py
# Version: 1
# Purpose: Shared pytest fixtures for tests/tools/.
#
# Provides:
#   - tool_executor: a fresh ToolExecutor bound to a temp workspace,
#     using contextvars.copy_context() isolation so each test sees its
#     own executor without polluting the module-level state.

import contextvars
import pytest
from pathlib import Path
from unittest.mock import MagicMock


@pytest.fixture
def tool_executor(tmp_path: Path):
    """Provide a fresh ToolExecutor scoped to a temp workspace.

    Uses the ContextVar token reset pattern to ensure the executor is
    cleaned up after the test, restoring whatever state existed before.
    This makes tests safe to run in parallel or in any order.
    """
    from src.tools.tool_executor import ToolExecutor, _executor_var

    # Provide a mock kernel so SemanticSearchManager doesn't need a real one
    mock_kernel = MagicMock()
    mock_kernel.config = {"citrine_model": "test-model"}

    executor = ToolExecutor(tmp_path, tmp_path, kernel=mock_kernel)
    token = _executor_var.set(executor)
    yield executor
    _executor_var.reset(token)
