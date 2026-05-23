# Citrine v0.0.6
# src/daemon.py
# Version: 1
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.

import asyncio
import threading
import time
from pathlib import Path
from typing import Optional


class IdleDaemon(threading.Thread):
    def __init__(self, workspace_root: Optional[Path] = None, check_interval: int = 10, status_callback=None):
        super().__init__(daemon=True, name="IdleDaemon")
        self.workspace_root = workspace_root or Path.cwd()
        self.memory_dir = self.workspace_root / ".citrine" / "memory"
        self.turns_dir = self.memory_dir / "turns"
        self.lock_file = self.memory_dir / ".dream_lock"
        self.check_interval = check_interval
        self._status_callback = status_callback

    def _try_clear_stale_lock(self) -> None:
        """Unlink a stale lock left by a crashed dream-loop (>1 hour old)."""
        try:
            if self.lock_file.exists():
                age = time.time() - self.lock_file.stat().st_mtime
                if age > 3600:
                    self.lock_file.unlink(missing_ok=True)
        except OSError:
            pass

    def get_unconsolidated_turns(self) -> list[Path]:
        workspace_dir = self.workspace_root / ".citrine" / "workspace"
        if not workspace_dir.exists():
            return []
        # Find all turns across all sessions that haven't been dreamed yet
        # The structure is workspace_dir / <session_id> / "turns" / "turn_<timestamp>_<turn_id>" / "turn.md"
        turns = []
        for p in workspace_dir.rglob("turn.md"):
            if p.parent.name.startswith("turn_"):
                turns.append(p)
        return turns

    def run(self):
        from src.agents.dream_loop import DreamLoop
        
        while True:
            time.sleep(self.check_interval)
            
            turns = self.get_unconsolidated_turns()
            count = len(turns)
            
            if count == 0:
                continue
                
            current_time = time.time()
            # Find the most recently modified turn file to determine inactivity
            latest_turn = max(turns, key=lambda p: p.stat().st_mtime)
            age_of_last_turn = current_time - latest_turn.stat().st_mtime

            # THE DREAM LOOP TRIGGER: 15+ turns OR 24 hours (86400s) of inactivity
            if count >= 15 or age_of_last_turn > 86400:
                self._try_clear_stale_lock()
                try:
                    with open(self.lock_file, "x") as f:
                        f.write("locked")
                    locked = True
                except FileExistsError:
                    locked = False

                if locked:
                    try:
                        if self._status_callback:
                            self._status_callback("Dreaming")
                        loop = DreamLoop(self.workspace_root)
                        asyncio.run(loop.run(turns))
                        
                        candidates = loop.get_promotion_candidates()
                        if candidates:
                            asyncio.run(loop.run_librarian(candidates))
                    except Exception as e:
                        try:
                            import logging
                            from logging.handlers import RotatingFileHandler
                            logger = logging.getLogger("daemon")
                            logger.addHandler(RotatingFileHandler(self.memory_dir / "daemon_telemetry.log", maxBytes=5*1024*1024, backupCount=1))
                            logger.error(f"DAEMON_ERROR: {e}")
                        except Exception:
                            pass
                    finally:
                        try:
                            self.lock_file.unlink()
                        except OSError:
                            pass
                        if self._status_callback:
                            self._status_callback("Idle")
