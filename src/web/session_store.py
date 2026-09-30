# Citrine v0.5.0
# src/web/session_store.py
# Purpose: Single source of truth for all session disk persistence.
#          Moved from src/web/session.py to eliminate duplicated rollback logic
#          and scattered disk queries.
#

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.agents.session_log import SessionLog
from src.core.checkpoint import checkpoint_mgr
from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT

if TYPE_CHECKING:
    from src.web.session import WebSession  # noqa: F401

logger = logging.getLogger("citrine.web.session_store")

# Resolved once at import time — sourced from canonical src.core.paths.
CITRINE_INSTALL_DIR = INSTALL_DIR
WORKSPACE_ROOT = WORKSPACE_ROOT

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


# ── Derived presentation cache (never an LLM history source) ──────────────────


def _presentation_path(workspace_root: Path, session_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_\-]+", session_id):
        raise ValueError("Invalid session ID format")
    sessions = (workspace_root / ".citrine" / "sessions").resolve()
    directory = (sessions / session_id).resolve()
    if not directory.is_relative_to(sessions):
        raise ValueError("Path traversal attempt detected")
    return directory / "presentation.json"


def _history_digest(session_log: SessionLog) -> str:
    canonical = json.dumps(session_log.to_disk(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def save_presentation_snapshot(
    workspace_root: Path, session_id: str, session_log: SessionLog, snapshot: dict,
) -> None:
    """Atomically replace the derived view, without creating deleted sessions.

    A history fingerprint prevents stale views overriding externally edited or
    rolled-back canonical history. No presentation data enters SessionLog.
    """
    path = _presentation_path(workspace_root, session_id)
    payload = {"version": 1, "history_digest": _history_digest(session_log), "snapshot": snapshot}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_presentation_snapshot(
    workspace_root: Path, session_id: str, session_log: SessionLog,
) -> dict | None:
    """Return a matching cache, or fall back to canonical reconstruction."""
    path = _presentation_path(workspace_root, session_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload["version"] != 1 or payload["history_digest"] != _history_digest(session_log):
            return None
        snapshot = payload["snapshot"]
        if (not isinstance(snapshot["seq"], int) or snapshot["seq"] < 0
                or not isinstance(snapshot["turns"], list)
                or not isinstance(snapshot["skill"], str)):
            return None
        for key in ("state", "tps", "ctxPct"):
            snapshot["status"][key]
        for key in ("used", "total"):
            snapshot["tool_budget"][key]
        for turn in snapshot["turns"]:
            turn["turnNumber"], turn["userMessage"], turn["response"]
            if not isinstance(turn["workGroup"]["blocks"], list):
                return None
        return snapshot
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("Ignoring invalid presentation cache for %s", session_id)
        return None


# ── Disk-level session queries ─────────────────────────────────────────────────


def list_sessions(workspace_root: Path) -> list[dict]:
    """List all available sessions with metadata, sorted newest first."""
    from src.web.state import ACTIVE_SESSIONS

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    session_dirs = []
    if sessions_dir.exists():
        session_dirs = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )

    seen_ids: set[str] = set()
    result: list[dict] = []

    # First, collect any active sessions in memory that have user prompt events and belong to this workspace
    for s_id, active in list(ACTIVE_SESSIONS.items()):
        active_dir = getattr(active, "session_dir", None)
        if active_dir is not None:
            try:
                if not Path(active_dir).resolve().is_relative_to(sessions_dir):
                    continue
            except (ValueError, AttributeError):
                continue
        elif not sessions_dir.exists():
            continue

        if active.session_log and active.session_log.events:
            has_user_prompt = any(
                ev.kind == "user" and ev.content and not ev.content.strip().startswith("<system_notice>")
                for ev in active.session_log.events
            )
            if has_user_prompt:
                seen_ids.add(s_id)
                if s_id not in _SESSION_TITLE_CACHE or _SESSION_TITLE_CACHE[s_id] == s_id:
                    for ev in active.session_log.events:
                        if ev.kind == "user" and ev.content and not ev.content.strip().startswith("<system_notice>"):
                            prompt_text = " ".join(ev.content.strip().split())
                            if prompt_text and prompt_text.lower() != "chat":
                                _SESSION_TITLE_CACHE[s_id] = prompt_text[:60] + ("…" if len(prompt_text) > 60 else "")
                                break
                title = _SESSION_TITLE_CACHE.get(s_id, s_id)
                created_at = s_id
                try:
                    dt = datetime.strptime(s_id, "%Y%m%d_%H%M%S")
                    created_at = dt.isoformat()
                except ValueError:
                    pass
                is_busy = bool(active._active_task and not active._active_task.done())
                result.append({
                    "id": s_id,
                    "title": title,
                    "relative_time": _relative_time(s_id),
                    "turn_count": max(1, active.turn_count),
                    "created_at": created_at,
                    "is_busy": is_busy,
                })

    for s in session_dirs:
        s_id = s.name
        if s_id in seen_ids:
            continue
        seen_ids.add(s_id)
        turns_dir = s / "turns"
        turn_count = 0
        if s_id in _SESSION_TITLE_CACHE:
            title = _SESSION_TITLE_CACHE[s_id]
            if turns_dir.exists():
                turn_count = sum(1 for e in turns_dir.iterdir() if e.name.startswith("turn_"))
        else:
            title = s_id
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
                                if title != s_id:
                                    break
                            except Exception:
                                pass

                    # 2. Fallback: parse turn.md User Goal if chat_history didn't yield a title
                    if title == s_id:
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

            if title != s_id:
                _SESSION_TITLE_CACHE[s_id] = title

        created_at = s_id
        try:
            dt = datetime.strptime(s_id, "%Y%m%d_%H%M%S")
            created_at = dt.isoformat()
        except ValueError:
            pass

        active = ACTIVE_SESSIONS.get(s_id)
        is_busy = bool(active and active._active_task and not active._active_task.done())
        result.append({
            "id": s_id,
            "title": title,
            "relative_time": _relative_time(s_id),
            "turn_count": turn_count,
            "created_at": created_at,
            "is_busy": is_busy,
        })

    result.sort(key=lambda x: x["id"], reverse=True)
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
    """Load and reconstruct turns for a session from memory or disk.

    Returns a list of reconstructed turn view-models (same as WebSession uses).
    """
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = (workspace_root / ".citrine" / "sessions").resolve()
    from src.web.state import ACTIVE_SESSIONS
    active = ACTIVE_SESSIONS.get(session_id)
    if active and active.session_log is not None:
        active_dir = getattr(active, "session_dir", None)
        belongs_to_ws = True
        if active_dir is not None:
            try:
                belongs_to_ws = Path(active_dir).resolve().is_relative_to(sessions_dir)
            except (ValueError, AttributeError):
                belongs_to_ws = False
        if belongs_to_ws:
            from src.web.reconstruction import reconstruct_turns_from_events
            if active.bridge._seeded or active.bridge._seq:
                return active.bridge.snapshot()["turns"]
            return reconstruct_turns_from_events(active.session_log.events)

    session_log = load_session_log(workspace_root, session_id) or SessionLog()
    snapshot = load_presentation_snapshot(workspace_root, session_id, session_log)
    if snapshot is not None:
        return snapshot["turns"]

    from src.web.reconstruction import reconstruct_turns_from_events

    return reconstruct_turns_from_events(session_log.events)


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
    # Capture the matching view before canonical rollback invalidates its hash.
    prior_log = active_session.session_log if active_session else load_session_log(workspace_root, session_id)
    prior_snapshot = (load_presentation_snapshot(workspace_root, session_id, prior_log)
                      if prior_log is not None else None)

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
        if prior_snapshot is not None:
            prior_snapshot["turns"] = [t for t in prior_snapshot["turns"] if t["turnNumber"] < target_turn]
            prior_snapshot["seq"] += 1
            prior_snapshot["status"]["state"] = "Idle"
            save_presentation_snapshot(workspace_root, session_id, session_log or SessionLog(), prior_snapshot)
            new_turns = prior_snapshot["turns"]

    return {
        "success": True,
        "target_turn": target_turn,
        "turns": new_turns,
        "reverted_files": reverted_files,
    }


def _reconstruct_turns(session_log: SessionLog) -> list[dict]:
    """Reconstruct turn view-models from a SessionLog (avoids circular import)."""
    try:
        from src.web.reconstruction import reconstruct_turns_from_events

        return reconstruct_turns_from_events(session_log.events)
    except Exception:
        return []
