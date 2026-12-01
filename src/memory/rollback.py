# Citrine
# src/memory/rollback.py
# Purpose: Single source of truth for session state rollback (`rollback_turn_state()`)
#          and undo target turn resolution (`resolve_undo_target()`).
#          Sole engine for Git checkpoint restoration, turn pruning, and history reserialization.
# Primary: rollback_turn_state, resolve_undo_target
#

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

import orjson

from src.core.checkpoint import checkpoint_mgr
from src.core.paths import get_turns_dir
from src.memory.database import purge_fts_entries
from src.memory.memory_scribe import clear_scratchpad
from src.memory.session_store import _SESSION_TITLE_CACHE, resolve_safe_session_dir

logger = logging.getLogger("citrine.memory.rollback")


def resolve_undo_target(
    arg: str,
    session_log: Any | None = None,
    current_turn: int = 1,
) -> int:
    """Resolve the target turn number for an undo or rollback operation.

    Parses an optional turn number from command arguments. If omitted or not a
    valid digit, defaults to the latest turn in session_log, falling back to
    current_turn.

    Args:
        arg: Command argument string (e.g. "2", "   ", "2 extra").
        session_log: Optional active SessionLog instance.
        current_turn: Fallback turn number when session_log has no turns.

    Returns:
        Integer turn target (always >= 1).
    """
    parts = arg.strip().split()
    if parts and parts[0].isdigit():
        return max(1, int(parts[0]))

    if session_log is not None:
        latest = getattr(session_log, "latest_turn", None)
        if latest is not None and latest > 0:
            return latest
        events = getattr(session_log, "events", None)
        if events:
            return max((e.turn for e in events), default=max(1, current_turn))

    return max(1, current_turn)


def rollback_turn_state(
    workspace_root: Path,
    session_id: str,
    target_turn: int,
    session_log: Any | None = None,
    scribe: Any | None = None,
) -> dict[str, Any]:
    """Rollback session state and workspace modifications to target_turn.

    Handles both online sessions (with an active in-memory session_log and/or
    scribe) and offline sessions (persisted on disk).

    1. Reverts workspace files via git checkpoint manager.
    2. Prunes disk turn folders `turn_*` where turn index >= target_turn.
    3. Truncates in-memory session_log (if provided) or disk chat_history.json.
    4. Reserializes chat_history.json into the latest remaining turn directory.
    5. Resets scratchpad if target_turn <= 1.

    Returns:
        dict with keys:
            success (bool): True if rollback completed.
            target_turn (int): The target turn rolled back to.
            turns (list[str]): Remaining turn directory names on disk.
            reverted_files (list[str]): File paths restored/removed in workspace.
    """
    # 1. Revert workspace files via git checkpoint manager
    reverted_files = checkpoint_mgr.rollback_to_checkpoint(
        workspace_root, session_id, target_turn
    )

    # 2. Prune disk turn directories
    session_dir = resolve_safe_session_dir(workspace_root, session_id)
    turns_dir = get_turns_dir(session_dir)
    pruned_turn_ids: set[str] = set()
    pruned_prefixes: list[str] = []

    def _record_and_prune(t_dir: Path) -> None:
        pruned_prefixes.append(str(t_dir))
        pruned_prefixes.append(str(t_dir.resolve()))
        turn_md = t_dir / "turn.md"
        if turn_md.exists():
            try:
                first_line = turn_md.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
                if first_line.startswith("# Turn "):
                    tid = first_line[7:].strip()
                    if tid:
                        pruned_turn_ids.add(tid)
            except (OSError, IndexError):
                pass
        if t_dir.name.startswith("turn_"):
            # Folder format is turn_YYYY-MM-DD_HHMMSS_<turn_id> (timestamp contains 1 underscore).
            parts = t_dir.name.split("_", 3)
            if len(parts) == 4 and parts[3]:
                pruned_turn_ids.add(parts[3])
            else:
                pruned_turn_ids.add(t_dir.name[5:])
        shutil.rmtree(t_dir, ignore_errors=True)

    if turns_dir.exists():
        for t_dir in sorted(turns_dir.glob("turn_*")):
            ch_file = t_dir / "chat_history.json"
            if ch_file.exists():
                try:
                    data = orjson.loads(ch_file.read_bytes())
                    max_t = 0
                    if isinstance(data, dict):
                        events = data.get("events", [])
                        if isinstance(events, list):
                            max_t = max(
                                (
                                    e.get("turn", 1)
                                    for e in events
                                    if isinstance(e, dict)
                                ),
                                default=0,
                            )
                    elif isinstance(data, list):
                        max_t = max(
                            (
                                msg.get("turn", 1)
                                for msg in data
                                if isinstance(msg, dict)
                            ),
                            default=0,
                        )
                    if max_t >= target_turn or (max_t == 0 and target_turn <= 1):
                        _record_and_prune(t_dir)
                except (OSError, orjson.JSONDecodeError, ValueError) as e:
                    logger.warning(
                        "Error inspecting turn dir %s during rollback: %s", t_dir, e
                    )
            else:
                parts = t_dir.name.split("_")
                if parts and parts[-1].isdigit():
                    if int(parts[-1]) >= target_turn:
                        _record_and_prune(t_dir)
                else:
                    # Non-numeric suffix (UUID turn directory) with no finalized chat_history.json
                    # represents an incomplete or aborted turn and cannot survive rollback.
                    _record_and_prune(t_dir)

    # 3. Truncate session log events
    if session_log is not None and hasattr(session_log, "events") and isinstance(session_log.events, list):
        session_log.events = [
            e for e in session_log.events if getattr(e, "turn", 1) < target_turn
        ]

    # 4. Reserialize into the most recent remaining turn directory
    remaining_turns = sorted(turns_dir.glob("turn_*")) if turns_dir.exists() else []
    if remaining_turns:
        latest_dir = remaining_turns[-1]
        ch_file = latest_dir / "chat_history.json"
        try:
            if session_log is not None:
                if hasattr(session_log, "to_disk"):
                    payload = session_log.to_disk()
                else:
                    payload = session_log
                ch_file.write_bytes(
                    orjson.dumps(payload, option=orjson.OPT_INDENT_2)
                )
            elif ch_file.exists():
                data = orjson.loads(ch_file.read_bytes())
                if isinstance(data, dict) and "events" in data and isinstance(data["events"], list):
                    data["events"] = [
                        e
                        for e in data["events"]
                        if isinstance(e, dict) and e.get("turn", 1) < target_turn
                    ]
                elif isinstance(data, list):
                    data = [
                        msg
                        for msg in data
                        if isinstance(msg, dict) and msg.get("turn", 1) < target_turn
                    ]
                ch_file.write_bytes(
                    orjson.dumps(data, option=orjson.OPT_INDENT_2)
                )
        except (OSError, orjson.JSONDecodeError, ValueError) as e:
            logger.warning(
                "Failed to update chat_history.json in %s: %s", latest_dir, e
            )

    # 5. Purge FTS index entries for rolled-back turns and reset scratchpad/title cache if <= 1
    purge_all = target_turn <= 1 or not remaining_turns
    if purge_all:
        pruned_prefixes.append(str(session_dir))
        pruned_prefixes.append(str(session_dir.resolve()))
    if pruned_turn_ids or pruned_prefixes or purge_all:
        purge_fts_entries(
            workspace_root,
            session_id=session_id,
            turn_ids=pruned_turn_ids,
            path_prefixes=pruned_prefixes,
            purge_all_session_turns=purge_all,
        )

    if target_turn <= 1:
        clear_scratchpad(scribe=scribe, session_dir=session_dir)
        _SESSION_TITLE_CACHE.pop(session_id, None)

    return {
        "success": True,
        "target_turn": target_turn,
        "turns": [t.name for t in remaining_turns],
        "reverted_files": reverted_files,
    }
