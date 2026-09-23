# Citrine v0.3.0
# tests/test_linter_regression.py
# Purpose: Run ruff on every file modified or added in the current Git working
#          tree so that agent-generated code is automatically linted before commit.
#          Only touches files that actually changed, leaving pre-existing violations
#          in unrelated files outside the scope of this check.

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Rule categories to enforce on agent-modified files.
# Matches Aider's default linter gate: errors (E), warnings (W), pyflakes (F),
# performance (PERF), and import hygiene (I). Deliberately excludes opinionated
# style rules (BLE001, S*, UP*, ANN*) that are prevalent in legacy code and
# would produce noisy retroactive failures.
_RUFF_SELECT = "E,W,F,PERF,I"

# Rules too noisy to enforce right now due to widespread pre-existing violations.
# Tighten these over time as the codebase is cleaned up.
_RUFF_IGNORE = ",".join([
    "E501",   # line-too-long        — 773 pre-existing, not worth the noise
    "E402",   # module-import-not-at-top — common pattern for lazy imports in CLI
    "W291",   # trailing-whitespace  — cosmetic, pre-existing everywhere
    "W293",   # whitespace-blank-line — cosmetic, pre-existing everywhere
])


def _get_modified_python_files() -> list[Path]:
    """Return paths of .py files that are modified or untracked in the working tree."""
    result = subprocess.run(
        ["git", "diff", "--name-only"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    modified = set(result.stdout.splitlines())

    # Also pick up untracked new files (git diff --name-only misses them)
    result_untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    untracked = set(result_untracked.stdout.splitlines())

    all_changed = modified | untracked
    py_files = [
        ROOT / f
        for f in all_changed
        if f.endswith(".py") and (ROOT / f).is_file()
    ]
    return py_files


def test_ruff_on_modified_files():
    """Ruff must report zero errors on every Python file touched in the working tree.

    This mirrors Aider's linter gate: agent-generated or agent-modified code is
    automatically linted so violations are caught before commit. Pre-existing
    violations in unmodified files are out of scope.
    """
    ruff_bin = ROOT / ".venv" / "bin" / "ruff"
    if not ruff_bin.exists():
        ruff_bin_str = shutil.which("ruff")
        if not ruff_bin_str:
            pytest.skip("ruff not installed in current environment")
        ruff_bin = Path(ruff_bin_str)

    modified_files = _get_modified_python_files()

    if not modified_files:
        # Nothing changed — nothing to lint. Pass trivially.
        return

    result = subprocess.run(
        [
            str(ruff_bin),
            "check",
            f"--select={_RUFF_SELECT}",
            f"--ignore={_RUFF_IGNORE}",
            "--",
            *[str(f) for f in modified_files],
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        file_list = "\n  ".join(str(f.relative_to(ROOT)) for f in modified_files)
        pytest.fail(
            f"Ruff found violations in agent-modified files:\n\n"
            f"{result.stdout}\n"
            f"Files checked:\n  {file_list}\n\n"
            f"Fix the violations above before committing. "
            f"Run: .venv/bin/ruff check --select={_RUFF_SELECT} "
            f"--ignore={_RUFF_IGNORE} <file>"
        )
