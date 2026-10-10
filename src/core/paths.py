# Citrine
# src/core/paths.py
# Purpose: Single source of truth for Citrine's installation and workspace paths.
#
# Owns:
#   - INSTALL_DIR: Canonical project root directory.
#   - WORKSPACE_ROOT: Canonical workspace directory (defaults to cwd or CITRINE_WORKSPACE_ROOT).
#   - CITRINE_SUBDIR: Canonical hidden data directory name (`.citrine`).
#   - Directory ignore/protection sets: `IGNORED_PARTS`, `PROTECTED_READ_ONLY_DIRS`.
#   - Subpath helpers for all .citrine/ subdirectories (`sessions/`, `logs/`, `memory/`,
#     `turns/`, `cache/`, `citrine_memory.db`) — use these instead of hardcoding layout strings.
#
# Subpath helpers accept an explicit root so callers can target either the
# install directory (global prompts, memory, pronunciations) or the workspace
# directory (sessions, logs, workspace manifest, FILE_TREE) without baking in
# a global assumption.

from __future__ import annotations

import os
from pathlib import Path

INSTALL_DIR: Path = Path(__file__).resolve().parents[2]

# The single canonical name for the hidden Citrine data directory.
CITRINE_SUBDIR: str = ".citrine"

# Standard workspace directory ignore sets and protected paths
IGNORED_PARTS: frozenset[str] = frozenset({
    ".venv",
    "venv",
    "__pycache__",
    ".git",
    "node_modules",
    "dist",
    "build",
    ".citrine",
    ".pytest_cache",
    ".import_linter_cache",
    ".ruff_cache",
    ".sys_backup",
})

PROTECTED_READ_ONLY_DIRS: frozenset[str] = frozenset({
    ".git",
    ".venv",
    "venv",
    ".github",
})


def get_workspace_root() -> Path:
    """Return the configured workspace root, defaulting to cwd or CITRINE_WORKSPACE_ROOT."""
    env_root = os.environ.get("CITRINE_WORKSPACE_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path.cwd().resolve()


WORKSPACE_ROOT: Path = get_workspace_root()

# ---------------------------------------------------------------------------
# .citrine/ subpath helpers
# ---------------------------------------------------------------------------


def get_citrine_dir(root: Path) -> Path:
    """Return the .citrine/ directory under *root* (not resolved)."""
    return root / CITRINE_SUBDIR


def get_sessions_dir(root: Path) -> Path:
    """Return the canonical sessions directory: <root>/.citrine/sessions/."""
    return root / CITRINE_SUBDIR / "sessions"


def get_session_dir(root: Path, session_id: str) -> Path:
    """Return the canonical directory for a single session: <root>/.citrine/sessions/<id>/."""
    return root / CITRINE_SUBDIR / "sessions" / session_id


def get_logs_dir(root: Path) -> Path:
    """Return the canonical logs directory: <root>/.citrine/logs/."""
    return root / CITRINE_SUBDIR / "logs"


def get_memory_dir(root: Path) -> Path:
    """Return the canonical memory directory: <root>/.citrine/memory/."""
    return root / CITRINE_SUBDIR / "memory"


def get_prompts_dir(root: Path) -> Path:
    """Return the canonical prompts directory: <root>/.citrine/prompts/."""
    return root / CITRINE_SUBDIR / "prompts"


def get_workspace_manifest_path(root: Path) -> Path:
    """Return the canonical workspace manifest: <root>/.citrine/workspace.yaml."""
    return root / CITRINE_SUBDIR / "workspace.yaml"


def get_murmurs_path(root: Path) -> Path:
    """Return the canonical murmurs file: <root>/.citrine/murmurs.yaml."""
    return root / CITRINE_SUBDIR / "murmurs.yaml"


def get_pronunciations_path(root: Path) -> Path:
    """Return the canonical pronunciations file: <root>/.citrine/pronunciations.yaml."""
    return root / CITRINE_SUBDIR / "pronunciations.yaml"


def get_turns_dir(session_dir: Path) -> Path:
    """Return the canonical turns directory for a session: <session_dir>/turns/."""
    return session_dir / "turns"


def get_db_path(root: Path) -> Path:
    """Return the canonical persistent database path: <root>/.citrine/memory/citrine_memory.db."""
    return get_memory_dir(root) / "citrine_memory.db"


def get_cache_dir(root: Path) -> Path:
    """Return the canonical cache directory: <root>/.citrine/cache/."""
    return root / CITRINE_SUBDIR / "cache"


__all__ = [
    "CITRINE_SUBDIR",
    "IGNORED_PARTS",
    "INSTALL_DIR",
    "PROTECTED_READ_ONLY_DIRS",
    "WORKSPACE_ROOT",
    "get_cache_dir",
    "get_citrine_dir",
    "get_db_path",
    "get_logs_dir",
    "get_memory_dir",
    "get_murmurs_path",
    "get_prompts_dir",
    "get_pronunciations_path",
    "get_session_dir",
    "get_sessions_dir",
    "get_turns_dir",
    "get_workspace_manifest_path",
    "get_workspace_root",
]


