# Citrine v0.5.0
# src/utils/file_utils.py
# Purpose: Workspace traversal, AST utilities, and file operation helpers.

import ast
import logging
import os
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)


from src.core.paths import IGNORED_PARTS, PROTECTED_READ_ONLY_DIRS

__all__ = [
    "IGNORED_PARTS",
    "PROTECTED_READ_ONLY_DIRS",
    "is_ignored_path",
    "iter_workspace_files",
    "iter_ast_trees",
    "safe_parse_ast",
]


def is_ignored_path(path: Path) -> bool:
    """Checks if a path should be ignored during workspace traversal."""
    return any(part in IGNORED_PARTS for part in path.parts)


def iter_workspace_files(root: Path, extensions: tuple[str, ...]) -> Iterator[Path]:
    """Yields files in the workspace matching the given extensions, skipping ignored directories."""
    ext_set = {e.lower() for e in extensions}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_PARTS]
        p_dir = Path(dirpath)
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext in ext_set:
                yield p_dir / fname


def iter_ast_trees(root: Path) -> Iterator[tuple[Path, ast.AST | Exception]]:
    """Generator to parse Python files and yield (path, AST or Exception)."""
    for path in iter_workspace_files(root, (".py",)):
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(content)
            yield path, tree
        except SyntaxError:
            continue
        except Exception as e:
            yield path, e


def safe_parse_ast(path: Path) -> ast.AST | None:
    """Safely parses a single Python file into an AST, returning None on failure."""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        return ast.parse(content)
    except Exception as e:
        logger.debug(f"Failed to parse AST for {path}: {e}")
        return None
