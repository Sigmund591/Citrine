# Citrine v0.5.0
# src/memory/session_store.py
# Purpose: Single source of truth for session disk persistence, metadata queries,
#          session listing, presentation snapshots, and log loading across TUI and Web.

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from src.core.paths import get_sessions_dir

logger = logging.getLogger("citrine.memory.session_store")

# ── Relative time calculation ───────────────────────────────────────────────────


def relative_time(session_name: str) -> str:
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


_relative_time = relative_time


# ── Session title cache ─────────────────────────────────────────────────────────

_SESSION_TITLE_CACHE: dict[str, str] = {}


def clear_session_title_cache() -> None:
    """Clear the in-memory cache of session titles."""
    _SESSION_TITLE_CACHE.clear()


# ── Derived presentation cache ──────────────────────────────────────────────────


def _presentation_path(workspace_root: Path, session_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_\-]+", session_id):
        raise ValueError("Invalid session ID format")
    sessions = get_sessions_dir(workspace_root).resolve()
    directory = (sessions / session_id).resolve()
    if not directory.is_relative_to(sessions):
        raise ValueError("Path traversal attempt detected")
    return directory / "presentation.json"


def _history_digest(session_log: Any) -> str:
    canonical = json.dumps(session_log.to_disk(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def save_presentation_snapshot(
    workspace_root: Path, session_id: str, session_log: Any, snapshot: dict
) -> None:
    """Atomically replace the derived view, without creating deleted sessions."""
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
    workspace_root: Path, session_id: str, session_log: Any
) -> dict | None:
    """Return a matching cache, or fall back to canonical reconstruction."""
    path = _presentation_path(workspace_root, session_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload["version"] != 1 or payload["history_digest"] != _history_digest(session_log):
            return None
        snapshot = payload["snapshot"]
        if (
            not isinstance(snapshot["seq"], int)
            or snapshot["seq"] < 0
            or not isinstance(snapshot["turns"], list)
            or not isinstance(snapshot["skill"], str)
        ):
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


def list_disk_sessions(workspace_root: Path) -> list[dict]:
    """Scan disk for all available sessions with metadata, sorted newest first."""
    sessions_dir = get_sessions_dir(workspace_root).resolve()
    session_dirs: list[Path] = []
    if sessions_dir.exists():
        session_dirs = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )

    result: list[dict] = []
    for s in session_dirs:
        s_id = s.name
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

        result.append({
            "id": s_id,
            "title": title,
            "relative_time": relative_time(s_id),
            "turn_count": turn_count,
            "created_at": created_at,
            "is_busy": False,
        })

    result.sort(key=lambda x: x["id"], reverse=True)
    return result


def load_session_log(workspace_root: Path, session_id: str) -> Any | None:
    """Load the latest SessionLog directly from the most recent turn directory."""
    if not re.match(r"^[a-zA-Z0-9_\-]+$", session_id):
        raise ValueError("Invalid session ID format")

    sessions_dir = get_sessions_dir(workspace_root).resolve()
    session_dir = (sessions_dir / session_id).resolve()

    if not session_dir.is_relative_to(sessions_dir) or not session_dir.exists():
        return None

    turns_dir = session_dir / "turns"
    if not turns_dir.exists():
        return None

    turns = sorted(list(turns_dir.glob("turn_*")))
    if not turns:
        return None

    latest_turn = turns[-1]
    history_file = latest_turn / "chat_history.json"
    if not history_file.exists():
        return None

    try:
        import importlib
        session_log_cls = importlib.import_module("src.agents.session_log").SessionLog
        return session_log_cls.from_disk(history_file)
    except Exception as e:
        logger.error("Failed to load chat_history.json for %s: %s", session_id, e)
        return None
