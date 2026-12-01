# Citrine
# src/utils/file_utils.py
# Purpose: Workspace traversal, AST utilities, and file operation helpers.

import ast
import logging
import os
from collections.abc import Iterator
from pathlib import Path

from src.core.paths import IGNORED_PARTS

logger = logging.getLogger(__name__)

__all__ = [
    "iter_ast_trees",
    "iter_workspace_files",
]


def iter_workspace_files(root: Path, extensions: tuple[str, ...]) -> Iterator[Path]:
    """Yields files in the workspace matching the given extensions, skipping ignored directories."""
    ext_set = {e.lower() for e in extensions}
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        p_dir = Path(dirpath)
        safe_dirs: list[str] = []
        for d in dirnames:
            if d in IGNORED_PARTS:
                continue
            try:
                resolved_dir = (p_dir / d).resolve()
            except OSError:
                continue
            if resolved_dir.is_relative_to(root_resolved):
                safe_dirs.append(d)
        dirnames[:] = safe_dirs
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext in ext_set:
                candidate = p_dir / fname
                try:
                    resolved = candidate.resolve()
                except OSError:
                    continue
                if resolved.is_file() and resolved.is_relative_to(root_resolved):
                    yield candidate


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
