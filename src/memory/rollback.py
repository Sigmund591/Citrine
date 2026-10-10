# Citrine
# src/memory/rollback.py
# Purpose: Single source of truth for session state rollback (`rollback_turn_state()`).
#          Sole engine for Git checkpoint restoration, turn pruning, and history reserialization.
# Primary: rollback_turn_state
#

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

import orjson

from src.core.checkpoint import checkpoint_mgr
from src.core.paths import get_turns_dir
from src.memory.paths import get_scratchpad_path, get_session_dir

logger = logging.getLogger("citrine.memory.rollback")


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
    session_dir = get_session_dir(session_id, workspace_root=workspace_root)
    turns_dir = get_turns_dir(session_dir)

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
                    if max_t >= target_turn:
                        shutil.rmtree(t_dir, ignore_errors=True)
                except (OSError, orjson.JSONDecodeError, ValueError) as e:
                    logger.warning(
                        "Error inspecting turn dir %s during rollback: %s", t_dir, e
                    )
            else:
                parts = t_dir.name.split("_")
                if parts and parts[-1].isdigit() and int(parts[-1]) >= target_turn:
                    shutil.rmtree(t_dir, ignore_errors=True)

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

    # 5. Reset scratchpad if rolling back to initial turn or prior
    if target_turn <= 1:
        if scribe is not None and hasattr(scribe, "clear_scratchpad"):
            scribe.clear_scratchpad()
        else:
            sp_file = get_scratchpad_path(session_dir=session_dir)
            if sp_file and sp_file.exists():
                try:
                    sp_file.write_text("", encoding="utf-8")
                except OSError as e:
                    logger.warning("Failed to reset scratchpad at %s: %s", sp_file, e)

    return {
        "success": True,
        "target_turn": target_turn,
        "turns": [t.name for t in remaining_turns],
        "reverted_files": reverted_files,
    }
