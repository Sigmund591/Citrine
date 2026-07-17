# Citrine v0.2.0
# src/daemon.py
# Version: 2
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.

import asyncio
import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional
from src.core import config as citrine_config


class IdleDaemon:
    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        install_dir: Optional[Path] = None,
        check_interval: int = 10,
        status_callback=None,
        semantic_manager=None,
        get_last_activity=None,
    ):
        self.workspace_root = workspace_root or Path.cwd()
        self.install_dir = install_dir or Path(__file__).resolve().parent.parent
        self.memory_dir = self.workspace_root / ".citrine" / "memory"
        self.turns_dir = self.memory_dir / "turns"
        self.lock_file = self.memory_dir / ".dream_lock"
        self.check_interval = check_interval
        self._status_callback = status_callback
        self._semantic_manager = semantic_manager
        self._get_last_activity = get_last_activity
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

        # Initialize logger once to avoid handler leak on repeated errors
        self.logger = logging.getLogger("daemon")
        if not self.logger.handlers:
            self.memory_dir.mkdir(parents=True, exist_ok=True)
            self.logger.addHandler(
                RotatingFileHandler(
                    self.memory_dir / "daemon_telemetry.log",
                    maxBytes=5 * 1024 * 1024,
                    backupCount=1,
                )
            )

    def _try_clear_stale_lock(self) -> None:
        """Unlink a stale lock left by a crashed dream-loop (default >1 hour old)."""
        stale_timeout = int(citrine_config.get("memory.stale_lock_timeout", 3600))
        try:
            if self.lock_file.exists():
                age = time.time() - self.lock_file.stat().st_mtime
                if age > stale_timeout:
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
            if not (p / ".dreamed").exists() and not (p / ".failed").exists() and (p / "turns").exists():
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

                # Incremental semantic index sync — runs on every tick.
                # sync_index() is already mtime-aware and no-ops quickly
                # when nothing has changed.
                if self._semantic_manager is not None:
                    try:
                        await self._semantic_manager.sync_index()
                    except Exception as idx_e:
                        self.logger.error(f"DAEMON_SYNC_INDEX_ERROR: {idx_e}")

                sessions = self.get_unconsolidated_sessions()
                count = len(sessions)

                wiki_enabled = citrine_config.get("memory.wiki_enabled", True)
                wiki_missing = wiki_enabled and not (self.memory_dir / "domain" / "workspace_overview.md").exists()

                if count == 0 and not wiki_missing:
                    continue

                current_time = time.time()
                # Use the TUI's activity timestamp if available; fall back
                # to current time (which effectively disables the idle trigger
                # until the callback is provided).
                if self._get_last_activity is not None:
                    last_activity = self._get_last_activity()
                else:
                    last_activity = current_time
                age_of_last_turn = current_time - last_activity if last_activity > 0 else 0

                idle_timeout = int(citrine_config.get("memory.dream_idle_timeout", 600))

                self.logger.info(f"DAEMON CHECK: count={count}, last_act={last_activity}, age={age_of_last_turn}, timeout={idle_timeout}")

                self._try_clear_stale_lock()

                # THE DAEMON TRIGGER: 
                # 1. We have un-dreamed sessions AND the idle timeout has elapsed
                # 2. OR the workspace wiki is completely missing (run immediately)
                if (count >= 1 and age_of_last_turn > idle_timeout) or wiki_missing:
                    try:
                        with open(self.lock_file, "x") as f:
                            f.write("locked")
                        locked = True
                    except FileExistsError:
                        locked = False

                    if locked:
                        try:
                            if count >= 1:
                                if self._status_callback:
                                    self._status_callback("Dreaming")
                                loop = DreamLoop(self.workspace_root, self.install_dir)
                                dream_result = await loop.run(sessions)
                                
                                # Cleanup ONLY successful sessions
                                for session_dir in dream_result.successful_sessions:
                                    try:
                                        (session_dir / ".dreamed").touch()
                                        raw_log = session_dir / "session_raw.log"
                                        if raw_log.exists():
                                            raw_log.unlink()
                                    except OSError:
                                        pass

                                def handle_retry(session_dir):
                                    retry_file = session_dir / ".dream_retries"
                                    retries = 0
                                    if retry_file.exists():
                                        try:
                                            retries = int(retry_file.read_text(encoding="utf-8").strip())
                                        except ValueError:
                                            pass
                                    retries += 1
                                    if retries >= 3:
                                        try:
                                            (session_dir / ".failed").touch()
                                            if retry_file.exists():
                                                retry_file.unlink()
                                        except OSError:
                                            pass
                                    else:
                                        try:
                                            retry_file.write_text(str(retries), encoding="utf-8")
                                        except OSError:
                                            pass

                                for session_dir in dream_result.empty_sessions:
                                    handle_retry(session_dir)

                                for session_dir in dream_result.failed_sessions:
                                    handle_retry(session_dir)

                                candidates = loop.get_promotion_candidates()
                                librarian_result = None
                                if candidates:
                                    librarian_result = await loop.run_librarian(candidates)
                                    
                                    # Replace successfully promoted staging files with pointers
                                    if librarian_result and librarian_result.promoted_files:
                                        for staging_file in librarian_result.promoted_files:
                                            topic = staging_file.stem
                                            pointer = (
                                                f"# {topic.replace('_', ' ').title()} Knowledge\n"
                                                f"This domain has been promoted to a permanent artifact.\n"
                                            )
                                            try:
                                                staging_file.write_text(pointer, encoding="utf-8")
                                            except OSError:
                                                pass

                            # Workspace Wiki pass (runs after dream, before unlock)
                            wiki_enabled = citrine_config.get("memory.wiki_enabled", True)
                            if wiki_enabled:
                                if self._status_callback:
                                    self._status_callback("Surveying")
                                from src.agents.wiki_loop import WorkspaceWikiLoop
                                wiki = WorkspaceWikiLoop(self.workspace_root, self.install_dir)
                                await wiki.run()

                            # Single consolidated MEMORY.md rebuild after all
                            # background loops have finished writing.
                            try:
                                from src.memory.memory_scribe import MemoryScribe

                                staging_dirs = citrine_config.get(
                                    "memory.staging_dirs", ["domain", "tools"]
                                )
                                memory_dir = self.workspace_root / ".citrine" / "memory"
                                MemoryScribe.rebuild_memory_index(memory_dir, staging_dirs)
                            except Exception as rebuild_e:
                                self.logger.error(
                                    f"DAEMON_REBUILD_ERROR: {rebuild_e}"
                                )
                        except Exception as e:
                            self.logger.error(f"DAEMON_ERROR: {e}")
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
                self.logger.error(f"DAEMON_OUTER_ERROR: {outer_e}")
