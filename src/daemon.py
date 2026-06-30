# Citrine v0.1.0
# src/daemon.py
# Version: 2
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.

import asyncio
import time
from pathlib import Path
from typing import Optional


class IdleDaemon:
    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        install_dir: Optional[Path] = None,
        check_interval: int = 10,
        status_callback=None,
    ):
        self.workspace_root = workspace_root or Path.cwd()
        self.install_dir = install_dir or Path(__file__).resolve().parent.parent
        self.memory_dir = self.workspace_root / ".citrine" / "memory"
        self.turns_dir = self.memory_dir / "turns"
        self.lock_file = self.memory_dir / ".dream_lock"
        self.check_interval = check_interval
        self._status_callback = status_callback
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    def _try_clear_stale_lock(self) -> None:
        """Unlink a stale lock left by a crashed dream-loop (>1 hour old)."""
        try:
            if self.lock_file.exists():
                age = time.time() - self.lock_file.stat().st_mtime
                if age > 3600:
                    self.lock_file.unlink(missing_ok=True)
        except OSError:
            pass

    def get_unconsolidated_sessions(self) -> list[Path]:
        workspace_dir = self.workspace_root / ".citrine" / "sessions"
        if not workspace_dir.exists():
            return []
        sessions = []
        for p in workspace_dir.iterdir():
            if not p.is_dir():
                continue
            if not (p / ".dreamed").exists() and (p / "turns").exists():
                sessions.append(p)
        return sessions

    def start(self):
        """Starts the daemon task on the current event loop."""
        if self._task is None:
            self._stop_event.clear()
            self._task = asyncio.create_task(self.run())

    async def stop(self):
        """Gracefully stops the daemon task."""
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def run(self):
        from src.agents.dream_loop import DreamLoop

        while not self._stop_event.is_set():
            try:
                try:
                    await asyncio.sleep(self.check_interval)
                except asyncio.CancelledError:
                    break

                sessions = self.get_unconsolidated_sessions()
                count = len(sessions)

                if count == 0:
                    continue

                current_time = time.time()
                # Find the most recently modified file across sessions to determine inactivity
                latest_time = 0.0
                for session in sessions:
                    for file in session.rglob("*"):
                        try:
                            if file.is_file() and file.stat().st_mtime > latest_time:
                                latest_time = file.stat().st_mtime
                        except OSError:
                            pass
                age_of_last_turn = current_time - latest_time if latest_time > 0 else 0

                from src.kernel.kernel_adapter import KernelAdapter
                kernel = KernelAdapter()
                memory_cfg = kernel.full_config.get("memory", {})
                idle_timeout = int(memory_cfg.get("dream_idle_timeout", 600))

                # THE DREAM LOOP TRIGGER: 1+ session AND configured seconds of absolute typing silence
                if count >= 1 and age_of_last_turn > idle_timeout:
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
                            loop = DreamLoop(self.workspace_root, self.install_dir)
                            await loop.run(sessions)

                            candidates = loop.get_promotion_candidates()
                            if candidates:
                                await loop.run_librarian(candidates)
                        except Exception as e:
                            try:
                                import logging
                                from logging.handlers import RotatingFileHandler

                                logger = logging.getLogger("daemon")
                                logger.addHandler(
                                    RotatingFileHandler(
                                        self.memory_dir / "daemon_telemetry.log",
                                        maxBytes=5 * 1024 * 1024,
                                        backupCount=1,
                                    )
                                )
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
            except asyncio.CancelledError:
                break
            except Exception as outer_e:
                try:
                    import logging
                    from logging.handlers import RotatingFileHandler
                    logger = logging.getLogger("daemon")
                    logger.addHandler(
                        RotatingFileHandler(
                            self.memory_dir / "daemon_telemetry.log",
                            maxBytes=5 * 1024 * 1024,
                            backupCount=1,
                        )
                    )
                    logger.error(f"DAEMON_OUTER_ERROR: {outer_e}")
                except Exception:
                    pass
