# Citrine
# src/core/checkpoint.py
# Purpose: Git-backed workspace turn checkpointing and isolated working-tree rollback.
#

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

from src.core.paths import CITRINE_SUBDIR, get_session_dir

logger = logging.getLogger("citrine.core.checkpoint")


class WorkspaceCheckpointManager:
    """Manages Git-backed workspace state checkpoints and rollbacks.

    Uses a private GIT_INDEX_FILE so that the user's active branch, HEAD,
    and manual staging area (.git/index) are completely untouched.
    """

    @staticmethod
    def _get_git_dir(workspace_root: Path) -> Path | None:
        """Resolve the .git directory for the workspace, or None if not a repository."""
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--git-dir"],
                cwd=workspace_root,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                git_dir_raw = res.stdout.strip()
                git_dir = Path(git_dir_raw)
                if not git_dir.is_absolute():
                    git_dir = (workspace_root / git_dir).resolve()
                return git_dir
        except (subprocess.SubprocessError, OSError) as e:
            logger.debug("Failed to detect git directory in %s: %s", workspace_root, e)
        return None

    def _get_checkpoints_file(self, workspace_root: Path, session_id: str) -> Path:
        """Return path to checkpoints.json for a session."""
        return get_session_dir(workspace_root, session_id) / "checkpoints.json"

    def _load_checkpoints(self, workspace_root: Path, session_id: str) -> dict[str, str]:
        """Load turn -> tree_sha mapping from disk."""
        chk_file = self._get_checkpoints_file(workspace_root, session_id)
        if not chk_file.exists():
            return {}
        try:
            data = json.loads(chk_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to load checkpoints from %s: %s", chk_file, e)
        return {}

    def _save_checkpoints(
        self, workspace_root: Path, session_id: str, checkpoints: dict[str, str]
    ) -> None:
        """Persist turn -> tree_sha mapping to disk."""
        chk_file = self._get_checkpoints_file(workspace_root, session_id)
        chk_file.parent.mkdir(parents=True, exist_ok=True)
        chk_file.write_text(json.dumps(checkpoints, indent=2), encoding="utf-8")

    def create_checkpoint(
        self, workspace_root: Path, session_id: str, turn: int
    ) -> str | None:
        """Capture an isolated snapshot of the current workspace working tree.

        Returns the Git tree SHA object, or None if the workspace is not a Git repo.
        """
        git_dir = self._get_git_dir(workspace_root)
        if not git_dir:
            logger.warning("Cannot create checkpoint: %s is not a Git repository", workspace_root)
            return None

        temp_index = git_dir / f"citrine_checkpoint_{session_id}"
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = str(temp_index)

        try:
            # 1. Stage all tracked and untracked (non-ignored) files into isolated index
            add_res = subprocess.run(
                ["git", "add", "-A"],
                cwd=workspace_root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if add_res.returncode != 0:
                logger.error("git add -A failed during checkpoint: %s", add_res.stderr)
                return None

            # 2. Write tree object without creating a commit or moving HEAD
            wt_res = subprocess.run(
                ["git", "write-tree"],
                cwd=workspace_root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if wt_res.returncode != 0:
                logger.error("git write-tree failed during checkpoint: %s", wt_res.stderr)
                return None

            tree_sha = wt_res.stdout.strip()

            # 3. Persist checkpoint mapping
            checkpoints = self._load_checkpoints(workspace_root, session_id)
            checkpoints[str(turn)] = tree_sha
            self._save_checkpoints(workspace_root, session_id, checkpoints)

            logger.info("Created checkpoint for session %s turn %d: %s", session_id, turn, tree_sha)
            return tree_sha
        except Exception:
            logger.exception("Exception during checkpoint creation")
            return None
        finally:
            if temp_index.exists():
                try:
                    temp_index.unlink()
                except OSError:
                    pass

    def get_checkpoint(
        self, workspace_root: Path, session_id: str, turn: int
    ) -> str | None:
        """Retrieve the tree SHA recorded before the given turn."""
        checkpoints = self._load_checkpoints(workspace_root, session_id)
        return checkpoints.get(str(turn))

    def rollback_to_checkpoint(
        self, workspace_root: Path, session_id: str, target_turn: int
    ) -> list[str]:
        """Rollback workspace modifications made during and after target_turn.

        Restores modified/deleted files to their pre-turn state and removes
        newly added files. Returns the list of restored and removed file paths.
        """
        git_dir = self._get_git_dir(workspace_root)
        if not git_dir:
            logger.warning("Cannot rollback: %s is not a Git repository", workspace_root)
            return []

        tree_sha = self.get_checkpoint(workspace_root, session_id, target_turn)
        if not tree_sha:
            logger.warning(
                "No checkpoint found for session %s turn %d", session_id, target_turn
            )
            return []

        temp_index = git_dir / f"citrine_rollback_{session_id}"
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = str(temp_index)

        reverted_files: list[str] = []

        try:
            # Stage current working tree into isolated index to compare against tree_sha
            subprocess.run(
                ["git", "add", "-A"],
                cwd=workspace_root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

            # Diff current index against target tree_sha using NUL-delimited raw paths (-z)
            # so Git never C-quotes or octal-escapes non-ASCII, quoted, or special filenames.
            diff_res = subprocess.run(
                ["git", "diff", "--name-status", "--no-renames", "-z", tree_sha],
                cwd=workspace_root,
                env=env,
                capture_output=True,
                check=False,
            )
            if diff_res.returncode != 0:
                err_msg = diff_res.stderr.decode("utf-8", errors="replace")
                logger.error("git diff failed during rollback: %s", err_msg)
                return []

            ws_resolved = workspace_root.resolve()
            tokens = diff_res.stdout.decode("utf-8", errors="surrogateescape").split("\0")
            idx = 0

            while idx + 1 < len(tokens):
                status = tokens[idx]
                if not status:
                    idx += 1
                    continue
                if status.startswith(("R", "C")) and idx + 2 < len(tokens):
                    rel_path = tokens[idx + 2]
                    idx += 3
                else:
                    rel_path = tokens[idx + 1]
                    idx += 2
                if not rel_path:
                    continue
                lexical_path = Path(os.path.normpath(ws_resolved / rel_path))

                # Safety guard: ensure lexical path and its resolved parent remain within workspace
                if lexical_path == ws_resolved or not lexical_path.is_relative_to(ws_resolved):
                    logger.warning("Skipping path traversal attempt in rollback: %s", rel_path)
                    continue
                try:
                    if not lexical_path.parent.resolve().is_relative_to(ws_resolved):
                        logger.warning("Skipping symlinked parent traversal in rollback: %s", rel_path)
                        continue
                except OSError:
                    continue

                if rel_path == CITRINE_SUBDIR or rel_path.startswith((f"{CITRINE_SUBDIR}/", f"{CITRINE_SUBDIR}\\")):
                    continue

                if status == "A":
                    # File was added since checkpoint -> remove it without following symlinks
                    if lexical_path.is_symlink():
                        try:
                            lexical_path.unlink()
                            reverted_files.append(rel_path)
                        except OSError as e:
                            logger.error("Failed to delete created symlink %s: %s", lexical_path, e)
                    else:
                        target_path = lexical_path.resolve()
                        if not target_path.is_relative_to(ws_resolved):
                            logger.warning("Skipping path traversal attempt in rollback: %s", rel_path)
                            continue
                        if target_path.is_file():
                            try:
                                target_path.unlink()
                                reverted_files.append(rel_path)
                            except OSError as e:
                                logger.error("Failed to delete created file %s: %s", target_path, e)
                        elif target_path.is_dir():
                            try:
                                shutil.rmtree(target_path)
                                reverted_files.append(rel_path)
                            except OSError as e:
                                logger.error("Failed to delete directory %s: %s", target_path, e)

                    # Prune empty parent directories up to workspace_root
                    p = lexical_path.parent
                    while p != ws_resolved and p.is_relative_to(ws_resolved) and not p.is_symlink():
                        try:
                            p.rmdir()
                            p = p.parent
                        except OSError:
                            break

                elif status in ("M", "D", "T"):
                    # File was modified, deleted, or typechanged -> restore exact state from tree_sha
                    if lexical_path.is_symlink():
                        try:
                            lexical_path.unlink()
                        except OSError:
                            pass
                    co_res = subprocess.run(
                        ["git", "checkout", tree_sha, "--", rel_path],
                        cwd=workspace_root,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if co_res.returncode == 0:
                        reverted_files.append(rel_path)
                    else:
                        logger.error(
                            "Failed to checkout %s from %s: %s",
                            rel_path,
                            tree_sha,
                            co_res.stderr,
                        )

            # Prune checkpoint entries for turns >= target_turn
            checkpoints = self._load_checkpoints(workspace_root, session_id)
            pruned = {
                k: v
                for k, v in checkpoints.items()
                if k.isdigit() and int(k) < target_turn
            }
            self._save_checkpoints(workspace_root, session_id, pruned)

            logger.info(
                "Rollback to turn %d completed for session %s (%d files reverted)",
                target_turn,
                session_id,
                len(reverted_files),
            )
            return reverted_files
        except Exception:
            logger.exception("Exception during rollback")
            return reverted_files
        finally:
            if temp_index.exists():
                try:
                    temp_index.unlink()
                except OSError:
                    pass


checkpoint_mgr = WorkspaceCheckpointManager()
