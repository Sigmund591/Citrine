# Citrine v0.2.0
# src/ui/mixins/memory_status_mixin.py
# Version: 1
# Purpose: Owns the 3-second memory-status polling timer and filesystem reads.
#          Pushes data into AgentStatePanel via update_memory_status().
#
# Owns:
#   - Memory status polling interval and timer lifecycle.
#   - Filesystem I/O for MEMORY.md, USER.md, and .dream_lock.
#   - Pushing aggregated memory stats to the panel widget.
#
# Does NOT own:
#   - Widget layout or rendering (agent_panel.py is a pure renderer).
#   - Session state or agent logic.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from textual import work

if TYPE_CHECKING:
    from pathlib import Path
    from textual.app import App
    BaseClass = App
else:
    BaseClass = object

logger = logging.getLogger("citrine.memory_status")


class MemoryStatusMixin(BaseClass):
    """Mixin that owns the periodic memory-status filesystem polling.

    Reads MEMORY.md, USER.md, and .dream_lock from disk every 3 seconds
    and pushes the data into AgentStatePanel via update_memory_status().

    This replaces the old refresh_memory_status() @work method that lived
    directly on AgentStatePanel (violating the "widgets are pure renderers"
    principle in docs/UI_CONVENTIONS.md).

    Pull into CitrineOS via the MRO:
        class CitrineOS(UIBridgeMixin, MurmurMixin, MemoryStatusMixin, SessionMixin, App): ...
    """

    def _start_memory_status_polling(self, workspace_root: "Path", install_dir: "Path") -> None:
        """Start the 3-second memory-status polling timer.

        Must be called from on_mount after the panel widget is available.
        Accepts install_dir so this mixin has no direct import from main.py.
        """
        self._memory_status_workspace_root = workspace_root
        self._memory_status_install_dir = install_dir
        self._memory_last_index_mtime = 0.0
        self._memory_last_user_mtime = 0.0
        # Kick off an immediate read, then schedule the recurring interval.
        self._poll_memory_status()
        self.set_interval(3.0, self._poll_memory_status)


    @work(thread=True)
    def _poll_memory_status(self) -> None:
        """Worker: reads memory files from disk and pushes data to the panel."""
        try:
            workspace_root = getattr(self, "_memory_status_workspace_root", None)
            install_dir = getattr(self, "_memory_status_install_dir", None)
            if install_dir is None or workspace_root is None:
                return
            
            workspace_memory_dir = workspace_root / ".citrine" / "memory"
            install_memory_dir = install_dir / ".citrine" / "memory"

            def _count_lines(path: "Path") -> int:
                with open(path, "r", encoding="utf-8") as f:
                    return sum(1 for _ in f)

            index_lines = 0
            idx_path = workspace_memory_dir / "MEMORY.md"
            try:
                import os
                mtime = os.path.getmtime(idx_path)
                if mtime > self._memory_last_index_mtime:
                    index_lines = _count_lines(idx_path)
                    self._memory_last_index_mtime = mtime
                else:
                    # File unchanged — read cached reactive value from panel
                    panel = getattr(self, "_panel", None)
                    index_lines = getattr(panel, "index_lines", 0) if panel else 0
            except OSError:
                self._memory_last_index_mtime = 0.0

            user_lines = 0
            usr_path = install_memory_dir / "USER.md"
            try:
                import os
                mtime = os.path.getmtime(usr_path)
                if mtime > self._memory_last_user_mtime:
                    user_lines = _count_lines(usr_path)
                    self._memory_last_user_mtime = mtime
                else:
                    panel = getattr(self, "_panel", None)
                    user_lines = getattr(panel, "user_lines", 0) if panel else 0
            except OSError:
                self._memory_last_user_mtime = 0.0

            dream_lock = (workspace_memory_dir / ".dream_lock").exists()

            # Push into the panel widget from the Textual thread
            panel = getattr(self, "_panel", None)
            if panel is not None:
                self.call_from_thread(
                    panel.update_memory_status, index_lines, user_lines, dream_lock
                )
        except Exception as e:
            logger.debug("Memory status poll failed: %s", e)
