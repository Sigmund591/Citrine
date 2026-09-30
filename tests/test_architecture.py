# Citrine v0.5.0
# tests/test_architecture.py
# Purpose: Run import-linter contracts as a test so boundary violations fail CI.

import os
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_import_boundaries():
    """Architectural layering is enforced by import-linter contracts in
    pyproject.toml. A failure here means a lower layer reached upward
    (e.g. kernel importing src.tui, or core importing src.agents)."""
    # lint_imports resolves the config relative to CWD, so anchor at the root.
    os.chdir(ROOT)
    # The CLI registers the user-option readers at import time via
    # configuration.configure(); replicate that so the use_cases API works.
    from importlinter import configuration

    configuration.configure()

    from importlinter.application import use_cases

    passed: bool = use_cases.lint_imports(config_filename="pyproject.toml")
    assert passed, (
        "Import boundary violated — see the contract report above. A lower "
        "layer imported a higher one (e.g. kernel -> src.tui, core -> src.agents)."
    )
