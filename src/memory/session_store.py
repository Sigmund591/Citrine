# Citrine
# src/memory/session_store.py
# Purpose: Single source of truth for session disk persistence, session ID generation
#          and same-second collision avoidance (`generate_session_id`), safe session directory
#          validation and path-traversal guard (`resolve_safe_session_dir`), metadata queries
#          (`list_disk_sessions`), session deletion (`delete_disk_session`), title formatting
#          and caching (`format_session_title`, `set_session_title`, `_SESSION_TITLE_CACHE`),
#          relative time calculations, presentation snapshots, and persisted event
#          normalization (`migrate_persisted_events`).

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.core.paths import get_sessions_dir, get_turns_dir
from src.core.schemas import ToolCall, TurnEvent
from src.memory.database import purge_fts_entries

logger = logging.getLogger("citrine.memory.session_store")


# ── Schemas & Data Contracts ───────────────────────────────────────────────────


class SessionMetadata(BaseModel):
    """Pydantic model representing session metadata returned by session queries."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    relative_time: str
    turn_count: int = 0
    created_at: str
    is_busy: bool = False

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def __setitem__(self, item: str, value: Any) -> None:
        setattr(self, item, value)

    def __contains__(self, item: str) -> bool:
        return hasattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)

    def keys(self):
        return self.__class__.model_fields.keys()

    def values(self):
        return [getattr(self, k) for k in self.__class__.model_fields]

    def items(self):
        return [(k, getattr(self, k)) for k in self.__class__.model_fields]

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


def _normalize_tool_calls(tool_calls: Any) -> list[ToolCall] | None:
    if not tool_calls or not isinstance(tool_calls, list):
        return None
    normalized: list[ToolCall] = []
    for idx, tc in enumerate(tool_calls):
        if not isinstance(tc, dict):
            continue
        item: dict[str, Any] = dict(tc)
        raw_id = item.get("id")
        item["id"] = (
            str(raw_id)
            if raw_id is not None and str(raw_id) != ""
            else f"call_{idx}"
        )
        item["type"] = "function"
        raw_fn = item.get("function")
        fn: dict[str, Any] = dict(raw_fn) if isinstance(raw_fn, dict) else {}
        raw_name = fn.get("name")
        fn["name"] = "" if raw_name is None else str(raw_name)
        raw_args = fn.get("arguments", "{}")
        if raw_args is None:
            fn["arguments"] = "{}"
        elif isinstance(raw_args, str):
            fn["arguments"] = raw_args
        else:
            fn["arguments"] = json.dumps(raw_args)
        item["function"] = fn
        normalized.append(item)  # type: ignore[arg-type]
    return normalized if normalized else None


class PersistedEvent(BaseModel):
    """Pydantic model representing an individual persisted session event on disk."""

    model_config = ConfigDict(extra="ignore")

    kind: Literal["user", "assistant", "tool", "system_notice"]
    content: str = ""
    timestamp: str = ""
    turn: int = 1
    name: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    unlocked_tools: list[str] | None = None
    elapsed_ms: int | None = None
    tps: float | None = None
    thinking: str | None = None
    turn_context: dict[str, Any] | None = None

    @field_validator("tool_calls", mode="before")
    @classmethod
    def _validate_tool_calls(cls, v: Any) -> list[ToolCall] | None:
        return _normalize_tool_calls(v)

    def to_turn_event(self) -> TurnEvent:
        """Convert to TurnEvent dataclass used by SessionLog and runtime pipelines."""
        return TurnEvent(
            kind=self.kind,
            content=self.content,
            timestamp=self.timestamp,
            turn=self.turn,
            name=self.name,
            tool_calls=self.tool_calls,
            tool_call_id=self.tool_call_id,
            unlocked_tools=self.unlocked_tools,
            elapsed_ms=self.elapsed_ms,
            tps=self.tps,
            thinking=self.thinking,
            turn_context=self.turn_context,
        )

    @classmethod
    def from_turn_event(cls, ev: TurnEvent) -> PersistedEvent:
        """Create a PersistedEvent from a TurnEvent dataclass."""
        return cls(
            kind=ev.kind,
            content=ev.content,
            timestamp=ev.timestamp,
            turn=ev.turn,
            name=ev.name,
            tool_calls=_normalize_tool_calls(ev.tool_calls),
            tool_call_id=ev.tool_call_id,
            unlocked_tools=ev.unlocked_tools,
            elapsed_ms=ev.elapsed_ms,
            tps=ev.tps,
            thinking=ev.thinking,
            turn_context=ev.turn_context,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize excluding None values for compact disk storage."""
        return {k: v for k, v in self.model_dump().items() if v is not None}

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)


class PersistedSessionHistory(BaseModel):
    """Pydantic model representing the envelope of chat_history.json persisted on disk."""

    model_config = ConfigDict(extra="ignore")

    schema_version: int = 2
    events: list[PersistedEvent] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize into canonical v2 disk structure."""
        return {
            "schema_version": self.schema_version,
            "events": [e.to_dict() for e in self.events],
        }


# ── Migration & Persistence Utilities ──────────────────────────────────────────


def migrate_persisted_events(data: Any) -> list[PersistedEvent]:
    """Migrate legacy v1 list[dict] or validate modern v2 events into typed PersistedEvents.

    Handles backward-compatibility migration:
    - v1 flat lists of dicts with role/content/raw_content/metadata stamps
    - v2 {"schema_version": 2, "events": [...]} envelopes
    - Bare/unwrapped event dicts
    - Gracefully recovers from malformed entries without failing
    """
    if not data:
        return []

    # If it's a v2 envelope dict or dictionary with "events"
    if isinstance(data, dict):
        raw_events = data.get("events")
        if isinstance(raw_events, list):
            events: list[PersistedEvent] = []
            for item in raw_events:
                if isinstance(item, PersistedEvent):
                    events.append(item)
                elif isinstance(item, dict):
                    try:
                        kind = item.get("kind") or item.get("role") or "user"
                        if kind not in ("user", "assistant", "tool", "system_notice"):
                            kind = "user"
                        raw_content = item.get("content")
                        content_str = (
                            ""
                            if raw_content is None
                            else (raw_content if isinstance(raw_content, str) else str(raw_content))
                        )
                        raw_ts = item.get("timestamp")
                        ts_str = "" if raw_ts is None else str(raw_ts)
                        raw_turn = item.get("turn")
                        turn_int = max(1, int(raw_turn)) if raw_turn is not None else 1
                        events.append(
                            PersistedEvent(
                                kind=kind,
                                content=content_str,
                                timestamp=ts_str,
                                turn=turn_int,
                                name=item.get("name"),
                                tool_calls=_normalize_tool_calls(item.get("tool_calls")),
                                tool_call_id=item.get("tool_call_id"),
                                unlocked_tools=item.get("unlocked_tools"),
                                elapsed_ms=item.get("elapsed_ms"),
                                tps=item.get("tps"),
                                thinking=item.get("thinking"),
                                turn_context=item.get("turn_context"),
                            )
                        )
                    except Exception:
                        continue
            return events

        # If data itself is a single event dict:
        if "kind" in data or "role" in data:
            data = [data]
        else:
            return []

    # If data is a list (legacy v1 or list of events)
    if isinstance(data, list):
        events = []
        inferred_turn = 0
        for msg in data:
            if not isinstance(msg, dict):
                continue

            role = msg.get("role") or msg.get("kind", "user")
            content = msg.get("content")
            raw_content = msg.get("raw_content")

            # Determine kind
            kind = role
            if role == "user" and isinstance(content, str) and content.strip().startswith("<system_notice>"):
                kind = "system_notice"
            elif kind not in ("user", "assistant", "tool", "system_notice"):
                kind = "user"

            # Extract clean content without coercing None to literal "None"
            raw_source = raw_content if raw_content is not None else content
            if raw_source is None:
                clean_content = ""
            elif isinstance(raw_source, str):
                clean_content = raw_source
            else:
                clean_content = str(raw_source)

            # Strip metadata prefix if present (e.g. [Metadata: ...]\n)
            clean_content = re.sub(r"^\[Metadata:[^\]]*\]\n?", "", clean_content)

            # Strip <tool_result> wrappers
            if kind == "tool":
                clean_content = re.sub(r"^<tool_result>\n?", "", clean_content)
                clean_content = re.sub(r"\n?</tool_result>$", "", clean_content)

            # Strip <system_notice> wrappers
            if kind == "system_notice":
                clean_content = re.sub(r"^<system_notice>\n?", "", clean_content)
                clean_content = re.sub(r"\n?</system_notice>$", "", clean_content)
                clean_content = clean_content.strip()

            raw_ts = msg.get("timestamp")
            ts_str = "" if raw_ts is None else str(raw_ts)

            raw_turn = msg.get("turn")
            if raw_turn is not None:
                turn_int = max(1, int(raw_turn))
                inferred_turn = max(inferred_turn, turn_int)
            else:
                if kind == "user" or inferred_turn == 0:
                    inferred_turn += 1
                turn_int = inferred_turn

            try:
                events.append(
                    PersistedEvent(
                        kind=kind,
                        content=clean_content,
                        timestamp=ts_str,
                        turn=turn_int,
                        name=msg.get("name"),
                        tool_calls=_normalize_tool_calls(msg.get("tool_calls")),
                        tool_call_id=msg.get("tool_call_id"),
                        unlocked_tools=msg.get("unlocked_tools"),
                        elapsed_ms=msg.get("elapsed_ms"),
                        tps=msg.get("tps"),
                        thinking=msg.get("thinking"),
                        turn_context=msg.get("turn_context"),
                    )
                )
            except Exception:
                continue

        return events

    return []


def load_persisted_session(path: Path) -> PersistedSessionHistory | None:
    """Load and migrate/validate a chat_history.json file into a PersistedSessionHistory model."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        events = migrate_persisted_events(data)
        schema_version = data.get("schema_version", 2) if isinstance(data, dict) else 2
        return PersistedSessionHistory(schema_version=schema_version, events=events)
    except Exception as e:
        logger.warning("Failed to load persisted session from %s: %s", path, e)
        return None


def save_persisted_session(path: Path, session_history: PersistedSessionHistory) -> None:
    """Atomically save a PersistedSessionHistory model to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = session_history.to_dict()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


# ── Session ID generation & relative time calculation ───────────────────────────


def generate_session_id(
    now: datetime | None = None,
    suffix: str | int | None = None,
    is_taken: Callable[[str], bool] | None = None,
) -> str:
    """Generate a canonical session ID formatted as YYYYMMDD_HHMMSS[_suffix].

    Uses local naive datetime by default to maintain consistency with `relative_time()`
    and turn event timestamps across TUI and Web interfaces.

    Args:
        now: Optional datetime override. If None, uses datetime.now().
        suffix: Optional unique suffix to append (e.g. hex or counter).
        is_taken: Optional predicate reporting whether a candidate ID is already in use.
            When it returns True, a random hex suffix is appended so two sessions
            created in the same second never share an ID.

    Returns:
        Canonical session identifier string.
    """
    session_id = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    clean_suffix = str(suffix).strip("_") if suffix is not None else ""
    if clean_suffix:
        session_id = f"{session_id}_{clean_suffix}"
    if is_taken is not None and is_taken(session_id):
        session_id = f"{session_id}_{uuid4().hex}"
    return session_id


def relative_time(session_name: str) -> str:
    """Convert a session ID (YYYYMMDD_HHMMSS...) to a relative time string."""
    try:
        dt = datetime.strptime(session_name[:15], "%Y%m%d_%H%M%S")
        now = datetime.now()
        delta = now - dt
        total_seconds = int(delta.total_seconds())

        if total_seconds < 60:
            return "just now"
        elif total_seconds < 3600:
            minutes = total_seconds // 60
            return f"{minutes}m ago"
        elif total_seconds < 86400:
            hours = total_seconds // 3600
            return f"{hours}h ago"
        elif delta.days <= 30:
            return f"{delta.days}d ago"
        else:
            months = delta.days // 30
            return f"{months}mo ago"
    except (ValueError, TypeError):
        return session_name


_relative_time = relative_time


# ── Session title cache ─────────────────────────────────────────────────────────

_SESSION_TITLE_CACHE: dict[str, str] = {}


def clear_session_title_cache() -> None:
    """Clear the in-memory cache of session titles."""
    _SESSION_TITLE_CACHE.clear()


def format_session_title(text: str, max_length: int = 60) -> str | None:
    """Format and sanitize a session title candidate.

    Normalizes whitespace and strips input. Rejects empty strings and the
    default 'chat' placeholder (case-insensitive). Truncates long strings to
    max_length characters and appends an ellipsis.

    Args:
        text: Raw text to format into a title.
        max_length: Maximum character length before truncation (default 60).

    Returns:
        Formatted title string, or None if text is empty or a placeholder.
    """
    if not text or not isinstance(text, str):
        return None
    cleaned = " ".join(text.strip().split())
    if not cleaned or cleaned.lower() == "chat":
        return None
    if len(cleaned) > max_length:
        return cleaned[:max_length] + "…"
    return cleaned


def set_session_title(
    session_id: str,
    raw_text: str,
    force: bool = False,
    max_length: int = 60,
) -> str | None:
    """Sanitize and record a session title in the title cache.

    Formats raw text via format_session_title. If valid, updates
    _SESSION_TITLE_CACHE[session_id] when force is True, or if the session ID
    currently lacks a title, or if the existing cached title is the raw session ID.

    Args:
        session_id: Identifier of the target session.
        raw_text: Candidate title string to format and cache.
        force: Whether to overwrite an existing non-default title.
        max_length: Maximum title length before truncation (default 60).

    Returns:
        The formatted title string, or None if raw_text is invalid.
    """
    formatted = format_session_title(raw_text, max_length=max_length)
    if not formatted:
        return None
    current = _SESSION_TITLE_CACHE.get(session_id)
    if force or current is None or current == session_id:
        _SESSION_TITLE_CACHE[session_id] = formatted
    return formatted


# ── Derived presentation cache ──────────────────────────────────────────────────

_RE_SAFE_SESSION_ID = re.compile(r"[a-zA-Z0-9_\-]+")


def resolve_safe_session_dir(workspace_root: Path, session_id: str) -> Path:
    """Validate session_id format and resolve its directory strictly inside sessions_dir."""
    if not _RE_SAFE_SESSION_ID.fullmatch(session_id):
        raise ValueError("Invalid session ID format")
    sessions = get_sessions_dir(workspace_root).resolve()
    directory = (sessions / session_id).resolve()
    if not directory.is_relative_to(sessions):
        raise ValueError("Path traversal attempt detected")
    return directory


def _presentation_path(workspace_root: Path, session_id: str) -> Path:
    return resolve_safe_session_dir(workspace_root, session_id) / "presentation.json"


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
            if not all(key in turn for key in ("turnNumber", "userMessage", "response", "workGroup")):
                return None
            work_group = turn["workGroup"]
            if not isinstance(work_group, dict) or not isinstance(work_group.get("blocks"), list):
                return None
        return snapshot
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("Ignoring invalid presentation cache for %s", session_id)
        return None


# ── Disk-level session queries ─────────────────────────────────────────────────


def list_disk_sessions(workspace_root: Path) -> list[SessionMetadata]:
    """Scan disk for all available sessions with metadata, sorted newest first."""
    sessions_dir = get_sessions_dir(workspace_root).resolve()
    session_dirs: list[Path] = []
    if sessions_dir.exists():
        session_dirs = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )

    result: list[SessionMetadata] = []
    for s in session_dirs:
        s_id = s.name
        turns_dir = get_turns_dir(s)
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
                    # 1. Primary: extract first user message from chat_history.json (v1 or v2)
                    for t in reversed(turns):
                        ch_file = t / "chat_history.json"
                        if ch_file.exists():
                            try:
                                data = json.loads(ch_file.read_text(encoding="utf-8"))
                                events = migrate_persisted_events(data)
                                for ev in events:
                                    if ev.kind == "user" and ev.content:
                                        fmt = format_session_title(ev.content)
                                        if fmt:
                                            title = fmt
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
                                        fmt = format_session_title(goal_match.group(1))
                                        if fmt:
                                            title = fmt
                                            break
                                except Exception:
                                    pass

            if title != s_id:
                _SESSION_TITLE_CACHE[s_id] = title

        created_at = s_id
        try:
            dt = datetime.strptime(s_id[:15], "%Y%m%d_%H%M%S")
            created_at = dt.isoformat()
        except (ValueError, TypeError):
            pass

        result.append(
            SessionMetadata(
                id=s_id,
                title=title,
                relative_time=relative_time(s_id),
                turn_count=turn_count,
                created_at=created_at,
                is_busy=False,
            )
        )

    result.sort(key=lambda x: x.id, reverse=True)
    return result


def load_session_log(workspace_root: Path, session_id: str) -> Any | None:
    """Load the latest SessionLog directly from the most recent turn directory."""
    session_dir = resolve_safe_session_dir(workspace_root, session_id)
    if not session_dir.exists():
        return None

    turns_dir = get_turns_dir(session_dir)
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


def delete_disk_session(workspace_root: Path, session_id: str) -> bool:
    """Safely delete a session directory from disk and purge its FTS5/cache entries."""
    target_dir = resolve_safe_session_dir(workspace_root, session_id)

    if not target_dir.exists():
        return False

    path_prefixes = [str(target_dir), str(target_dir.resolve())]
    shutil.rmtree(target_dir)
    _SESSION_TITLE_CACHE.pop(session_id, None)
    purge_fts_entries(
        workspace_root,
        session_id=session_id,
        path_prefixes=path_prefixes,
        purge_all_session_turns=True,
    )
    return True


__all__ = [
    "PersistedEvent",
    "PersistedSessionHistory",
    "SessionMetadata",
    "_SESSION_TITLE_CACHE",
    "_history_digest",
    "_presentation_path",
    "_relative_time",
    "clear_session_title_cache",
    "delete_disk_session",
    "format_session_title",
    "generate_session_id",
    "list_disk_sessions",
    "load_persisted_session",
    "load_presentation_snapshot",
    "load_session_log",
    "migrate_persisted_events",
    "relative_time",
    "resolve_safe_session_dir",
    "save_persisted_session",
    "save_presentation_snapshot",
    "set_session_title",
]


