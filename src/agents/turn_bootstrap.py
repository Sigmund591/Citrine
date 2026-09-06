# Citrine v0.3.0
# src/agents/turn_bootstrap.py
# Purpose: Single entry point for all pre-loop per-turn setup.
#

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("citrine.turn_bootstrap")


def _humanize_idle_gap(prev_ts: str, now_local: datetime, threshold_seconds: int) -> Optional[str]:
    """Return a coarse elapsed-time phrase ("4 hours") for the gap between the
    previous event and now, or None if the gap is below threshold / unparseable.

    Models infer elapsed time from token volume (Token-Time Hypothesis,
    arXiv:2506.05790), which is blind to idle gaps that contain no tokens — the
    hours a user is away between turns. Event timestamps are naive LOCAL time
    (agent_loop stamps them with datetime.now()), so the gap MUST be measured
    against a naive-local `now`, never the anchor's UTC current_time — mixing the
    two would inject the local↔UTC offset as a phantom gap.

    Coarse by floor division on purpose: the model needs "a long break happened",
    not precision.
    """
    if threshold_seconds <= 0 or not prev_ts:
        return None
    try:
        prev_dt = datetime.strptime(prev_ts, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None
    seconds = (now_local - prev_dt).total_seconds()
    if seconds < threshold_seconds:
        return None
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} minute" + ("s" if minutes != 1 else "")
    hours = int(seconds // 3600)
    if hours < 24:
        return f"{hours} hour" + ("s" if hours != 1 else "")
    days = int(seconds // 86400)
    return f"{days} day" + ("s" if days != 1 else "")


@dataclass
class TurnSetup:
    """Everything execute_turn needs before it can start run_loop."""

    turn_id: str
    turn_dir: Path
    tool_results_dir: Path
    system_content: str


def replay_tool_unlocks(tool_registry: Any, session_log: Any) -> None:
    """Reset discovered tools, then replay unlocks from session history.

    Replays ONLY the structured `unlocked_tools` field on prior tool events —
    never from text markers, which any content flowing through a tool result
    could forge. (Sessions saved before this field existed simply require
    load_skill to be called again.) Discards the resulting replay events so
    they aren't misattributed to this turn's first live tool call.
    """
    tool_registry.clear_discovered_tools()

    for event in session_log.events:
        if event.kind == "tool":
            for t_name in event.unlocked_tools or []:
                tool_registry.unlock_tool(str(t_name))

    tool_registry.drain_unlock_events()


def _get_git_info(workspace_root: Path) -> tuple[Optional[str], Optional[int]]:
    """Returns (branch_name, dirty_file_count) or (None, None) if not a git repo."""
    git_dir = workspace_root / ".git"
    if not git_dir.exists():
        return None, None
    try:
        branch = None
        head_file = git_dir / "HEAD"
        if head_file.exists():
            head_content = head_file.read_text(encoding="utf-8").strip()
            if head_content.startswith("ref: refs/heads/"):
                branch = head_content[16:]
            else:
                branch = head_content[:8]

        import subprocess
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        if res.returncode == 0:
            dirty_count = len([line for line in res.stdout.splitlines() if line.strip()])
            return branch, dirty_count
        return branch, 0
    except Exception:
        return None, None


async def bootstrap_turn(
    scribe: Any,
    tool_registry: Any,
    session_log: Any,
    prompt_builder: Any,
    user_goal: str,
    *,
    workspace_root: Path,
    install_dir: Path,
    session_id: Optional[str],
    active_mode: str,
    ui: Optional[Any] = None,
) -> TurnSetup:
    """Single entry point for all pre-loop setup.

    Creates the turn directory, replays tool unlocks, and assembles the
    system prompt. Returns a `TurnSetup` the caller uses to bind session
    state and start `run_loop`.
    """
    turn_id = str(uuid.uuid4())
    turn_dir = scribe.create_turn_context(turn_id)
    tool_results_dir = turn_dir / "tool_results"

    replay_tool_unlocks(tool_registry, session_log)

    if session_id:
        from datetime import timezone
        from zoneinfo import ZoneInfo
        import yaml
        from src.core import config as _cfg
        from src.utils import llm_utils

        tz_setting = str(_cfg.get("agent.timezone", "local")).strip()
        if tz_setting.lower() == "local":
            now = datetime.now().astimezone()
        elif tz_setting.lower() == "utc":
            now = datetime.now(timezone.utc)
        else:
            try:
                now = datetime.now(ZoneInfo(tz_setting))
            except (KeyError, Exception):
                now = datetime.now().astimezone()

        now_iso = now.strftime("%Y-%m-%dT%H:%M:%S%z")
        current_turn = session_log.events[-1].turn if session_log.events else 0

        scratchpad_data = {
            "current_time": now_iso,
            "session_id": session_id,
            "current_turn": current_turn,
            "current_workspace": str(workspace_root),
        }

        # Surface the tokenless idle gap since the last activity of any kind
        if session_log.events:
            gap_threshold = int(_cfg.get("agent.gap_annotation_threshold_seconds", 900))
            idle = _humanize_idle_gap(
                session_log.events[-1].timestamp, datetime.now(), gap_threshold
            )
            if idle:
                scratchpad_data["time_since_last_activity"] = idle

        # Context Budget & Token Utilization
        context_limit = int(_cfg.get("kernel.context_window", 65535))
        approx_tokens = llm_utils.estimate_tokens(str(session_log.to_disk())) if session_log else 0
        pct = min(100, round((approx_tokens / max(1, context_limit)) * 100))

        scratchpad_data["context_tokens_used"] = approx_tokens
        scratchpad_data["context_window_limit"] = context_limit
        scratchpad_data["context_utilization_pct"] = f"{pct}%"

        # Runtime & Model Backend Info
        scratchpad_data["active_backend"] = str(_cfg.get("kernel.backend", "ollama"))
        scratchpad_data["active_model"] = str(_cfg.get("kernel.citrine_model", "qwen3.5_9b_citrine:latest"))

        # Unlocked Skills
        unlocked = sorted(list(getattr(tool_registry, "discovered_skills", [])))
        if unlocked:
            scratchpad_data["unlocked_skills"] = unlocked

        # Git Status Anchor
        branch, dirty_cnt = _get_git_info(workspace_root)
        if branch:
            scratchpad_data["git_branch"] = branch
            if dirty_cnt is not None:
                scratchpad_data["git_dirty_files_count"] = dirty_cnt
        
        session_dir = workspace_root / ".citrine" / "sessions" / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        scratchpad_path = session_dir / "scratchpad.yaml"
        with open(scratchpad_path, "w", encoding="utf-8") as f:
            yaml.dump(scratchpad_data, f, default_flow_style=False, sort_keys=False)

    # Ensure MEMORY.md index is up-to-date before assembling system prompt
    if hasattr(scribe, "rebuild_index"):
        try:
            await asyncio.to_thread(scribe.rebuild_index)
        except Exception as e:
            logger.debug("Pre-turn memory index rebuild failed: %s", e)

    system_content = prompt_builder.build_master_index_prompt(
        workspace_root,
        install_dir,
        required_context=[],
        session_id=session_id,
        active_mode=active_mode,
    )

    return TurnSetup(
        turn_id=turn_id,
        turn_dir=turn_dir,
        tool_results_dir=tool_results_dir,
        system_content=system_content,
    )
