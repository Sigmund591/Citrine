# Citrine v0.5.0
# src/ui/controllers/memory_status_controller.py
# Purpose: Periodic memory-status polling and AgentStatePanel update controller.

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from main import CitrineOS

logger = logging.getLogger("citrine.memory_status")


class MemoryStatusController:
    """Controller that owns periodic memory-status filesystem polling.

    Reads MEMORY.md and USER.md from disk and pushes data into AgentStatePanel.
    """

    def __init__(self, app: CitrineOS):
        self.app = app
        self._workspace_root: Path | None = None
        self._install_dir: Path | None = None
        self._last_index_mtime = 0.0
        self._last_user_mtime = 0.0

    def start_polling(self, workspace_root: Path, install_dir: Path) -> None:
        """Start the 3-second memory-status polling timer."""
        self._workspace_root = workspace_root
        self._install_dir = install_dir
        self._last_index_mtime = 0.0
        self._last_user_mtime = 0.0
        self.poll()
        self.app.set_interval(3.0, self.poll)

    def poll(self) -> None:
        """Dispatches a worker thread to read memory files and push to panel."""
        self.app.run_worker(self._poll_memory_status_worker, thread=True)

    def _poll_memory_status_worker(self) -> None:
        """Worker thread: reads memory files from disk and pushes data to panel."""
        try:
            if self._install_dir is None or self._workspace_root is None:
                return

            workspace_memory_dir = self._workspace_root / ".citrine" / "memory"
            install_memory_dir = self._install_dir / ".citrine" / "memory"

            def _count_lines(path: Path) -> int:
                with open(path, "r", encoding="utf-8") as f:
                    return sum(1 for _ in f)

            index_lines = 0
            idx_path = workspace_memory_dir / "MEMORY.md"
            try:
                mtime = os.path.getmtime(idx_path)
                if mtime > self._last_index_mtime:
                    index_lines = _count_lines(idx_path)
                    self._last_index_mtime = mtime
                else:
                    panel = getattr(self.app, "_panel", None)
                    index_lines = getattr(panel, "index_lines", 0) if panel else 0
            except OSError:
                self._last_index_mtime = 0.0

            user_lines = 0
            usr_path = install_memory_dir / "USER.md"
            try:
                mtime = os.path.getmtime(usr_path)
                if mtime > self._last_user_mtime:
                    user_lines = _count_lines(usr_path)
                    self._last_user_mtime = mtime
                else:
                    panel = getattr(self.app, "_panel", None)
                    user_lines = getattr(panel, "user_lines", 0) if panel else 0
            except OSError:
                self._last_user_mtime = 0.0

            panel = getattr(self.app, "_panel", None)
            if panel is not None:
                self.app.call_from_thread(
                    panel.update_memory_status, index_lines, user_lines
                )
        except Exception as e:
            logger.debug("Memory status poll failed: %s", e)
