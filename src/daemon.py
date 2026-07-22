# Citrine v0.2.0
# src/daemon.py
# Version: 2
# Purpose: Runs the Dream Loop and Librarian daemon in a background thread.
#
# Owns:
#   - Polling interval orchestration for background tasks.
#   - Timeout and trigger logic for the Wiki Loop and Dream Loop.
#
# Does NOT own:
#   - Filesystem I/O or directory state mutations (handled by MemoryScribe).
#   - Artifact synthesis or file stub generation (handled by DreamLoop/Librarian).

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
        is_agent_busy=None,
        get_active_session_id=None,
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
        self._is_agent_busy = is_agent_busy
        self._get_active_session_id = get_active_session_id
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

        # Wiki pass bookkeeping: FILE_TREE.md mtime as of the last successful
        # wiki write (staleness baseline), the mtime at the last failed
        # attempt (retry-cap reset condition), and the failure counter.
        self._wiki_synced_mtime: Optional[float] = self._file_tree_mtime()
        self._wiki_attempt_mtime: Optional[float] = None
        self._wiki_retry_count = 0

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

    def _file_tree_mtime(self) -> Optional[float]:
        ft = self.workspace_root / ".citrine" / "FILE_TREE.md"
        try:
            return ft.stat().st_mtime if ft.exists() else None
        except OSError:
            return None

    def _agent_is_busy(self) -> bool:
        return self._is_agent_busy is not None and bool(self._is_agent_busy())

    def _push_status(self, state: str) -> None:
        """Update the status bar unless a foreground turn owns it."""
        if self._status_callback is None or self._agent_is_busy():
            return
        self._status_callback(state)

    def _wiki_state(self) -> tuple[bool, bool]:
        """Return (wiki_missing_due, wiki_stale) for the wiki pass trigger.

        The missing-wiki trigger is capped: after ``memory.wiki_max_retries``
        failed generation attempts it stays suppressed until FILE_TREE.md is
        regenerated. Staleness compares FILE_TREE.md's mtime against the
        baseline recorded at the last successful wiki write.
        """
        if not citrine_config.get("memory.wiki_enabled", True):
            return False, False

        mtime = self._file_tree_mtime()
        wiki_file = self.memory_dir / "domain" / "workspace_overview.md"

        if not wiki_file.exists():
            # A re-indexed workspace (changed or newly appeared FILE_TREE.md)
            # resets the failure cap.
            if mtime is not None and mtime != self._wiki_attempt_mtime:
                self._wiki_retry_count = 0
            max_retries = int(citrine_config.get("memory.wiki_max_retries", 3))
            return self._wiki_retry_count < max_retries, False

        if self._wiki_synced_mtime is None:
            # Wiki pre-exists but we have no baseline (e.g. FILE_TREE.md
            # appeared after startup): adopt the current mtime.
            self._wiki_synced_mtime = mtime
            return False, False

        stale = mtime is not None and mtime > self._wiki_synced_mtime
        return False, stale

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
        # Never consolidate the session the user is currently in: dreaming it
        # marks it .dreamed, which would hide all its later turns forever.
        active_id = self._get_active_session_id() if self._get_active_session_id else None
        sessions = []
        for p in workspace_dir.iterdir():
            if not p.is_dir():
                continue
            if active_id is not None and p.name == active_id:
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

                # Never contend with an in-flight agent turn: dream and wiki
                # passes hit the same backend the foreground model uses.
                if self._agent_is_busy():
                    continue

                sessions = self.get_unconsolidated_sessions()
                count = len(sessions)

                wiki_missing, wiki_stale = self._wiki_state()

                if count == 0 and not wiki_missing and not wiki_stale:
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
                # 1. Un-dreamed sessions exist AND the idle timeout has elapsed
                # 2. OR the workspace wiki is missing (run immediately, retry-capped)
                # 3. OR the wiki is stale (workspace re-indexed) AND idle elapsed
                idle_elapsed = age_of_last_turn > idle_timeout
                dream_due = count >= 1 and idle_elapsed
                wiki_due = wiki_missing or (wiki_stale and idle_elapsed)

                if dream_due or wiki_due:
                    try:
                        with open(self.lock_file, "x") as f:
                            f.write("locked")
                        locked = True
                    except FileExistsError:
                        locked = False

                    if locked:
                        try:
                            # Dream and wiki passes fail independently: a
                            # dream crash must not suppress the wiki pass.
                            if dream_due:
                                try:
                                    self._push_status("Dreaming")
                                    loop = DreamLoop(self.workspace_root, self.install_dir)
                                    await loop.run(sessions)

                                    candidates = loop.get_promotion_candidates()
                                    if candidates:
                                        await loop.run_librarian(candidates)
                                except Exception as dream_e:
                                    self.logger.error(f"DAEMON_DREAM_ERROR: {dream_e}")

                            if wiki_due:
                                mtime_at_run = self._file_tree_mtime()
                                try:
                                    self._push_status("Surveying")
                                    from src.agents.wiki_loop import WorkspaceWikiLoop
                                    wiki = WorkspaceWikiLoop(self.workspace_root, self.install_dir)
                                    await wiki.run()
                                except Exception as wiki_e:
                                    self.logger.error(f"DAEMON_WIKI_ERROR: {wiki_e}")

                                if (self.memory_dir / "domain" / "workspace_overview.md").exists():
                                    self._wiki_synced_mtime = mtime_at_run
                                    self._wiki_retry_count = 0
                                else:
                                    self._wiki_retry_count += 1
                                    self._wiki_attempt_mtime = mtime_at_run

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
                            self._push_status("Idle")
            except asyncio.CancelledError:
                break
            except Exception as outer_e:
                self.logger.error(f"DAEMON_OUTER_ERROR: {outer_e}")
