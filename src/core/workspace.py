# Citrine
# src/core/workspace.py
# Purpose: Single Source of Truth (SSOT) for workspace non-UI filesystem lifecycle operations,
#          including critical file backups, local indexing, master registry management,
#          and canonical one-shot workspace lifecycle initialization (`initialize_workspace`).

import logging
import shutil
from pathlib import Path

from src.core import config as citrine_config
from src.core.paths import get_citrine_dir

logger = logging.getLogger("citrine.workspace")


class WorkspaceManager:
    def __init__(self, workspace_root: Path, install_dir: Path):
        self.root = workspace_root.resolve()
        self.install_dir = install_dir.resolve()

    def initialize_workspace(self) -> None:
        """Run standard workspace bootstrap: restore system files and build indices."""
        self.ensure_critical_system_files()
        self.generate_local_index()
        self.update_master_index()

    def ensure_critical_system_files(self) -> None:
        """Ported from main.py boilerplate."""
        install_citrine_dir = get_citrine_dir(self.install_dir)
        backup_dir = install_citrine_dir / ".sys_backup"

        critical_items = ["config.default.yaml", "murmurs.yaml", "prompts", "memory", "pronunciations.yaml"]

        def _sync_path(src: Path, dst: Path, is_backup: bool = False):
            if src.is_dir():
                ignore_func = shutil.ignore_patterns("*.lock", "*.log", "*.db", "*.db-*") if is_backup else None
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst, ignore=ignore_func)
            else:
                shutil.copy2(src, dst)

        # 1. Restore missing items from backup
        if backup_dir.exists():
            for item in critical_items:
                target_path = install_citrine_dir / item
                backup_path = backup_dir / item
                if backup_path.exists():
                    if not target_path.exists():
                        try:
                            _sync_path(backup_path, target_path, is_backup=False)
                        except Exception as e:
                            logger.error(f"Failed to restore {item}: {e}")
                    elif backup_path.is_dir() and item == "memory":
                        # Merge missing files if the directory exists (e.g. if the scribe recreated memory/ before us)
                        for f in backup_path.rglob("*"):
                            if f.is_file():
                                rel = f.relative_to(backup_path)
                                tgt_f = target_path / rel
                                if not tgt_f.exists():
                                    try:
                                        tgt_f.parent.mkdir(parents=True, exist_ok=True)
                                        shutil.copy2(f, tgt_f)
                                    except Exception:
                                        pass

        # 2. Update backups from current items
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            for item in critical_items:
                target_path = install_citrine_dir / item
                backup_path = backup_dir / item
                if target_path.exists():
                    _sync_path(target_path, backup_path, is_backup=True)
        except Exception as e:
            logger.error(f"Failed to backup critical files: {e}")

    def generate_local_index(self) -> None:
        """Scan local project files and create FILE_TREE.md."""
        citrine_dir = get_citrine_dir(self.root)
        citrine_dir.mkdir(parents=True, exist_ok=True)
        index_path = citrine_dir / "FILE_TREE.md"

        from src.core.paths import IGNORED_PARTS

        default_ignores = sorted(list(IGNORED_PARTS))
        ignore_dirs = set(citrine_config.get("workspace.ignore_dirs", default_ignores))
        max_depth = int(citrine_config.get("workspace.tree_max_depth", 4))

        lines = [
            "# LOCAL PROJECT FILE TREE",
            f"Workspace root: `{self.root.name}/`",
            "All paths below are relative to the workspace root (use `./` or bare relative paths with tools).\n",
            "```text",
            "./",
        ]

        def _scan(directory: Path, depth: int = 1):
            if depth > max_depth:
                return
            try:
                items = sorted(
                    list(directory.iterdir()), key=lambda x: (not x.is_dir(), x.name)
                )
                # AGENTS.md is intentionally NOT excluded here: the agent must be
                # able to discover the file exists via this tree before it can read
                # it. file_ops.py's _is_read_only guard already protects it from
                # writes — that guard alone is sufficient to keep it safe.
                filtered = [
                    item
                    for item in items
                    if item.name not in ignore_dirs
                    and not item.name.startswith(".")
                ]
            except PermissionError:
                return

            prefix = "  " * depth
            for item in filtered:
                try:
                    if not item.resolve().is_relative_to(self.root):
                        continue
                except OSError:
                    continue
                if item.is_dir() and not item.is_symlink():
                    lines.append(f"{prefix}- {item.name}/")
                    _scan(item, depth + 1)
                else:
                    lines.append(f"{prefix}- {item.name}")

        _scan(self.root)
        lines.append("```")

        try:
            index_path.write_text("\n".join(lines), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to write auto-globbed FILE_TREE.md: {e}")

    def update_master_index(self) -> None:
        """Maintain global registry of known project trees."""
        master_index_path = get_citrine_dir(self.install_dir) / "MASTER_INDEX.md"
        master_index_path.parent.mkdir(parents=True, exist_ok=True)

        known_workspaces = set()
        if master_index_path.exists():
            try:
                content = master_index_path.read_text(encoding="utf-8")
                for line in content.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        known_workspaces.add(line)
            except OSError:
                pass

        known_workspaces.add(str(self.root))

        lines = ["# GLOBAL WORKSPACE REGISTRY\n"]
        lines.extend(sorted(known_workspaces))

        try:
            master_index_path.write_text("\n".join(lines), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to update MASTER_INDEX.md: {e}")

    def backup_file(self, file_path: Path) -> None:
        """Create an instant safe copy of a specific file in the .sys_backup folder."""
        if file_path.exists():
            try:
                # Route the backup directly into the .sys_backup architecture
                rel_path = file_path.relative_to(get_citrine_dir(self.install_dir))
                backup_path = get_citrine_dir(self.install_dir) / ".sys_backup" / rel_path
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file_path, backup_path)
            except Exception as e:
                logger.error(f"Failed to backup {file_path.name} to sys_backup: {e}")


def initialize_workspace(
    workspace_root: Path | None = None,
    install_dir: Path | None = None,
) -> WorkspaceManager:
    """Canonical one-shot workspace initializer across TUI and Web runtimes.

    Creates WorkspaceManager, restores critical files, and regenerates local/master indices.
    """
    from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT

    root = workspace_root if workspace_root is not None else WORKSPACE_ROOT
    install = install_dir if install_dir is not None else INSTALL_DIR
    mgr = WorkspaceManager(root, install)
    mgr.initialize_workspace()
    return mgr


__all__ = ["WorkspaceManager", "initialize_workspace"]
