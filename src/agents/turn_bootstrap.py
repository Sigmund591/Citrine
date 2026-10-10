# Citrine
# src/agents/turn_bootstrap.py
# Purpose: Single entry point for all pre-loop per-turn setup.
#

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.memory.paths import get_scratchpad_path

logger = logging.getLogger("citrine.turn_bootstrap")


def _humanize_idle_gap(prev_ts: str, now_local: datetime, threshold_seconds: int) -> str | None:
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
    turn_context: dict[str, Any] | None = None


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


def _get_git_info(workspace_root: Path) -> tuple[str | None, int | None]:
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
    session_id: str | None,
    active_mode: str,
    ui: Any | None = None,
    model: str | None = None,
    backend: str | None = None,
    llm_config: dict[str, Any] | None = None,
    context_window: int | None = None,
) -> TurnSetup:
    """Single entry point for all pre-loop setup.

    Creates the turn directory, replays tool unlocks, and assembles the
    system prompt. Returns a `TurnSetup` the caller uses to bind session
    state and start `run_loop`.

    Args:
        scribe: Persistence and directory manager for the active session.
        tool_registry: Registry of available and discovered tools.
        session_log: Chat history log for turn context and wire formatting.
        prompt_builder: Builder instance assembling system prompt parts.
        user_goal: The user prompt or instruction initiating this turn.
        workspace_root: Absolute path to the active workspace.
        install_dir: Absolute path to the Citrine installation root.
        session_id: Unique identifier for the active session.
        active_mode: Execution mode ('agent', 'plan', 'chat').
        ui: Optional UI bridge instance for posting updates.
        model: Active model identifier overriding global disk configuration.
        backend: Active LLM backend provider overriding global disk configuration.
        llm_config: Optional private LLM configuration dictionary.
        context_window: Optional context window limit in tokens.

    Returns:
        TurnSetup containing turn ID, directories, system content, and turn telemetry.
    """
    turn_id = str(uuid.uuid4())
    turn_dir = scribe.create_turn_context(turn_id)
    tool_results_dir = turn_dir / "tool_results"

    replay_tool_unlocks(tool_registry, session_log)

    session_environment: dict[str, Any] = {}
    turn_telemetry: dict[str, Any] = {}
    if session_id:
        from zoneinfo import ZoneInfo

        from src.core import config as _cfg
        from src.utils import llm_utils

        # Invariant session data (messages[0] / system prompt)
        effective_model = model or _cfg.get_active_model(llm_config)
        effective_backend = (
            backend
            or (llm_config.get("backend") if llm_config else None)
            or (llm_config.get("active_backend") if llm_config else None)
            or _cfg.resolve_backend_for_model(effective_model, llm_config)
            or str(_cfg.get("llm.active_backend") or _cfg.get("llm.backend", "ollama"))
        )
        context_limit = int(
            context_window
            or (llm_config.get("context_window") if llm_config else None)
            or _cfg.get("llm.context_window", 65535)
        )
        session_environment = {
            "session_id": session_id,
            "current_workspace": str(workspace_root),
            "context_window_limit": context_limit,
            "active_backend": str(effective_backend),
            "active_model": effective_model,
        }

        # Volatile per-turn telemetry (stamped at turn boundary on user message)
        tz_setting = str(_cfg.get("agent.timezone", "local")).strip()
        if tz_setting.lower() == "local":
            now = datetime.now().astimezone()
        elif tz_setting.lower() == "utc":
            now = datetime.now(UTC)
        else:
            try:
                now = datetime.now(ZoneInfo(tz_setting))
            except (KeyError, Exception):
                now = datetime.now().astimezone()

        now_iso = now.strftime("%Y-%m-%dT%H:%M:%S%z")
        current_turn = session_log.events[-1].turn if session_log and session_log.events else 0

        turn_telemetry = {
            "current_time": now_iso,
            "current_turn": current_turn,
        }

        # Surface the tokenless idle gap since the last activity of any kind
        if session_log and session_log.events:
            gap_threshold = int(_cfg.get("agent.gap_annotation_threshold_seconds", 900))
            ref_event = session_log.events[-2] if len(session_log.events) > 1 else session_log.events[-1]
            idle = _humanize_idle_gap(
                ref_event.timestamp, datetime.now(), gap_threshold
            )
            if idle:
                turn_telemetry["time_since_last_activity"] = idle

        # Context Budget & Token Utilization
        approx_tokens = llm_utils.estimate_tokens(str(session_log.to_disk())) if session_log else 0
        pct = min(100, round((approx_tokens / max(1, context_limit)) * 100))

        turn_telemetry["context_tokens_used"] = approx_tokens
        turn_telemetry["context_utilization_pct"] = f"{pct}%"

        # Git Status Anchor
        branch, dirty_cnt = _get_git_info(workspace_root)
        if branch:
            turn_telemetry["git_branch"] = branch
            if dirty_cnt is not None:
                turn_telemetry["git_dirty_files_count"] = dirty_cnt

        # Unlocked Skills
        unlocked = sorted(list(getattr(tool_registry, "discovered_skills", [])))
        if unlocked:
            turn_telemetry["unlocked_skills"] = unlocked

        # Scratchpad Anchor (stamped at turn boundary on user message, preserving messages[0] prefix)
        sp_path = get_scratchpad_path(scribe)
        if sp_path is None:
            # Scribe may not have a session_dir yet during early bootstrap;
            # fall back to the active tool executor's session context.
            try:
                from src.tools.workspace_context import get_executor
                ex = get_executor()
                executor_session_dir = ex.get_session_dir() if hasattr(ex, "get_session_dir") else None
                sp_path = get_scratchpad_path(session_dir=executor_session_dir)
            except Exception:
                pass
        if sp_path and sp_path.exists():
            try:
                sp_text = sp_path.read_text(encoding="utf-8").strip()
                if sp_text:
                    turn_telemetry["scratchpad"] = sp_text
            except Exception as e:
                logger.debug("Pre-turn scratchpad read failed: %s", e)

        # Attach turn_telemetry to the active turn's user event in session_log
        if session_log and session_log.events:
            for ev in reversed(session_log.events):
                if ev.kind == "user" and ev.turn == current_turn:
                    ev.turn_context = turn_telemetry
                    break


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
        environment=session_environment,
    )

    return TurnSetup(
        turn_id=turn_id,
        turn_dir=turn_dir,
        tool_results_dir=tool_results_dir,
        system_content=system_content,
        turn_context=turn_telemetry,
    )
