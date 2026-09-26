# Citrine v0.5.0
# web/session_store.py
# Purpose: Single source of truth for all session disk persistence.
#          Moved from web/session.py to eliminate duplicated rollback logic
#          and scattered disk queries.
#

from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.agents.session_log import SessionLog
from src.core.checkpoint import checkpoint_mgr

if TYPE_CHECKING:
    from web.session import WebSession  # noqa: F401

logger = logging.getLogger("citrine.web.session_store")

# Resolved once at import time — same as main.py's module-level constants.
CITRINE_INSTALL_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = Path.cwd().resolve()

# ── Relative time ──────────────────────────────────────────────────────────────


def _relative_time(session_name: str) -> str:
    """Convert a session ID (YYYYMMDD_HHMMSS) to a relative time string."""
    try:
        dt = datetime.strptime(session_name, "%Y%m%d_%H%M%S")
        now = datetime.now()
        delta = now - dt

        if delta.days > 30:
            months = delta.days // 30
            return f"{months}mo ago"
        elif delta.days > 0:
            return f"{delta.days}d ago"
        elif delta.seconds > 3600:
            hours = delta.seconds // 3600
            return f"{hours}h ago"
        elif delta.seconds > 60:
            minutes = delta.seconds // 60
            return f"{minutes}m ago"
        else:
            return "just now"
    except ValueError:
        return session_name


# ── Session title cache ─────────────────────────────────────────────────────────

_SESSION_TITLE_CACHE: dict[str, str] = {}


def clear_session_title_cache() -> None:
    """Clear the in-memory cache of session titles."""
    _SESSION_TITLE_CACHE.clear()


# ── Disk-level session queries ─────────────────────────────────────────────────


def list_sessions(workspace_root: Path) -> list[dict]:
    """List all available sessions with metadata, sorted newest first."""
    sessions_dir = workspace_root / ".citrine" / "sessions"
    if not sessions_dir.exists():
        return []

    result = []
    session_dirs = sorted(
        [d for d in sessions_dir.iterdir() if d.is_dir()],
        key=lambda x: x.name,
        reverse=True,
    )

    for s in session_dirs:
        turns_dir = s / "turns"
        turn_count = 0
        if s.name in _SESSION_TITLE_CACHE:
            title = _SESSION_TITLE_CACHE[s.name]
            if turns_dir.exists():
                turn_count = sum(1 for e in turns_dir.iterdir() if e.name.startswith("turn_"))
        else:
            title = s.name
            if turns_dir.exists():
                turns = sorted(list(turns_dir.glob("turn_*")))
                turn_count = len(turns)
                if turns:
                    # 1. Primary: extract first user message from chat_history.json
                    for t in reversed(turns):
                        ch_file = t / "chat_history.json"
                        if ch_file.exists():
                            try:
                                data = json.loads(ch_file.read_text(encoding="utf-8"))
                                for ev in data.get("events", []):
                                    if ev.get("kind") == "user" and ev.get("content"):
                                        prompt_text = " ".join(ev["content"].strip().split())
                                        if prompt_text and prompt_text.lower() != "chat":
                                            title = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
                                            break
                                if title != s.name:
                                    break
                            except Exception:
                                pass

                    # 2. Fallback: parse turn.md User Goal if chat_history didn't yield a title
                    if title == s.name:
                        for t in turns:
                            first_turn_md = t / "turn.md"
                            if first_turn_md.exists():
                                try:
                                    content = first_turn_md.read_text(encoding="utf-8")
                                    goal_match = re.search(r"\*\*User Goal:\*\*\s*(.*)", content)
                                    if goal_match:
                                        goal = " ".join(goal_match.group(1).strip().split())
                                        if goal and goal.lower() != "chat":
                                            title = goal[:60] + ("…" if len(goal) > 60 else "")
                                            break
                                except Exception:
                                    pass

            if title != s.name:
                _SESSION_TITLE_CACHE[s.name] = title

        created_at = s.name
        try:
            dt = datetime.strptime(s.name, "%Y%m%d_%H%M%S")
            created_at = dt.isoformat()
        except ValueError:
            pass

        result.append({
            "id": s.name,
            "title": title,
            "relative_time": _relative_time(s.name),
            "turn_count": turn_count,
            "created_at": created_at,
        })

    return result


def load_session_log(workspace_root: Path, session_id: str) -> SessionLog | None:
    """Load the latest SessionLog directly from the most recent turn directory.

    Returns None if no turns exist or the session ID is invalid.
    """
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    session_dir = (sessions_dir / session_id).resolve()

    if not session_dir.is_relative_to(sessions_dir) or not session_dir.exists():
        return None

    turns_dir = session_dir / "turns"
    if not turns_dir.exists():
        return None

    turns = sorted(turns_dir.glob("turn_*"))
    if not turns:
        return None

    history_file = None
    for turn_dir in reversed(turns):
        candidate = turn_dir / "chat_history.json"
        if candidate.exists():
            history_file = candidate
            break

    if not history_file:
        return None

    try:
        return SessionLog.from_disk(history_file)
    except Exception as e:
        logger.error("Failed to load session log for %s: %s", session_id, e)
        return None


def load_session_history(workspace_root: Path, session_id: str) -> list[dict]:
    """Load and reconstruct turns for a session from disk.

    Returns a list of reconstructed turn view-models (same as WebSession uses).
    """
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    session_dir = (sessions_dir / session_id).resolve()

    if not session_dir.is_relative_to(sessions_dir) or not session_dir.exists():
        return []

    turns_dir = session_dir / "turns"
    if not turns_dir.exists():
        return []

    turns = sorted(turns_dir.glob("turn_*"))
    if not turns:
        return []

    history_file = None
    for turn_dir in reversed(turns):
        candidate = turn_dir / "chat_history.json"
        if candidate.exists():
            history_file = candidate
            break

    if not history_file:
        return []

    try:
        session_log = SessionLog.from_disk(history_file)
        from web.reconstruction import reconstruct_turns_from_events

        return reconstruct_turns_from_events(session_log.events)
    except Exception as e:
        logger.error("Failed to load session history for %s: %s", session_id, e)
        return []


def delete_session(workspace_root: Path, session_id: str) -> bool:
    """Safely delete a session directory from disk."""
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    target_dir = (sessions_dir / session_id).resolve()

    if not target_dir.is_relative_to(sessions_dir):
        raise ValueError("Path traversal attempt detected")

    if not target_dir.exists():
        return False

    shutil.rmtree(target_dir)
    _SESSION_TITLE_CACHE.pop(session_id, None)
    return True


# ── Unified rollback ──────────────────────────────────────────────────────────


def rollback_session(
    workspace_root: Path,
    session_id: str,
    target_turn: int,
    active_session: WebSession | None = None,
) -> dict[str, Any]:
    """Rollback a session to a specific turn number.

    Handles both online sessions (active WebSocket connection) and offline
    sessions (no active connection). For online sessions, updates the
    in-memory session_log directly. For offline sessions, loads the latest
    chat_history.json from disk, truncates it, and re-saves.

    Returns a standardised result dict with keys:
      success, target_turn, turns, reverted_files
    """
    # 1. Revert workspace files via git checkpoint manager
    reverted_files = checkpoint_mgr.rollback_to_checkpoint(
        workspace_root, session_id, target_turn
    )

    # 2. Truncate turn directories
    sessions_dir = workspace_root / ".citrine" / "sessions"
    session_dir = sessions_dir / session_id
    turns_dir = session_dir / "turns"

    if turns_dir.exists():
        for t_dir in sorted(turns_dir.glob("turn_*")):
            ch_file = t_dir / "chat_history.json"
            if ch_file.exists():
                try:
                    s_log = SessionLog.from_disk(ch_file)
                    max_t = max((e.turn for e in s_log.events), default=0)
                    if max_t >= target_turn:
                        shutil.rmtree(t_dir, ignore_errors=True)
                except Exception as e:
                    logger.warning(
                        "Error inspecting turn dir %s during rollback: %s", t_dir, e
                    )

    # 3. Update session log (online vs offline)
    if active_session is not None:
        # Online: update in-memory session log directly
        active_session.session_log.events = [
            e for e in active_session.session_log.events if getattr(e, "turn", 1) < target_turn
        ]
        active_session.turn_count = max(1, target_turn - 1)

        # Re-save into the most recent remaining turn directory
        remaining_turns = sorted(turns_dir.glob("turn_*")) if turns_dir.exists() else []
        if remaining_turns:
            latest_dir = remaining_turns[-1]
            ch_file = latest_dir / "chat_history.json"
            try:
                import orjson

                ch_file.write_bytes(
                    orjson.dumps(active_session.session_log.to_disk(), option=orjson.OPT_INDENT_2)
                )
            except Exception as e:
                logger.warning(
                    "Failed to update chat_history.json in %s: %s", latest_dir, e
                )
        new_turns = _reconstruct_turns(active_session.session_log)
    else:
        # Offline: load, truncate, and re-save chat_history.json
        session_log = load_session_log(workspace_root, session_id)
        if session_log is not None:
            session_log.events = [
                e for e in session_log.events if getattr(e, "turn", 1) < target_turn
            ]
            remaining_turns = sorted(turns_dir.glob("turn_*")) if turns_dir.exists() else []
            if remaining_turns:
                latest_dir = remaining_turns[-1]
                ch_file = latest_dir / "chat_history.json"
                try:
                    import orjson

                    ch_file.write_bytes(
                        orjson.dumps(session_log.to_disk(), option=orjson.OPT_INDENT_2)
                    )
                except Exception as e:
                    logger.warning(
                        "Failed to update chat_history.json in %s: %s", latest_dir, e
                    )
            new_turns = _reconstruct_turns(session_log)
        else:
            new_turns = []

    return {
        "success": True,
        "target_turn": target_turn,
        "turns": new_turns,
        "reverted_files": reverted_files,
    }


def _reconstruct_turns(session_log: SessionLog) -> list[dict]:
    """Reconstruct turn view-models from a SessionLog (avoids circular import)."""
    try:
        from web.reconstruction import reconstruct_turns_from_events

        return reconstruct_turns_from_events(session_log.events)
    except Exception:
        return []
