# Citrine v0.2.0
# src/utils/file_utils.py
# Version: 1
# Purpose: Workspace traversal, AST utilities, and file operation helpers.

import ast
import logging
from pathlib import Path
from typing import Iterator, Tuple

logger = logging.getLogger(__name__)


def is_ignored_path(path: Path) -> bool:
    """Checks if a path should be ignored during workspace traversal."""
    ignored_parts = {
        ".venv",
        "__pycache__",
        ".git",
        "node_modules",
        "dist",
        "build",
        ".citrine",
    }
    return any(part in ignored_parts for part in path.parts)


def iter_workspace_files(root: Path, extensions: tuple[str, ...]) -> Iterator[Path]:
    """Yields files in the workspace matching the given extensions, skipping ignored directories."""
    for ext in extensions:
        for path in root.rglob(f"*{ext}"):
            if not is_ignored_path(path):
                yield path


def iter_ast_trees(root: Path) -> Iterator[Tuple[Path, ast.AST | Exception]]:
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
