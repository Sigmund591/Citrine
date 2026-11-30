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

from src.core.probes import get_git_status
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

    Replays the structured `unlocked_tools` field on prior tool events alongside
    any out-of-band tools unlocked directly on the registry before the turn
    started (such as via `/skill` or UI skill toggles). Discards the resulting
    replay events so they aren't misattributed to this turn's first live tool call.
    """
    raw_unlock_events = getattr(tool_registry, "_unlock_events", None)
    pending_out_of_band = (
        list(raw_unlock_events)
        if isinstance(raw_unlock_events, (list, set, tuple))
        else []
    )
    raw_pinned = getattr(tool_registry, "_pinned_unlocked_tools", None)
    pinned_tools = (
        set(raw_pinned) if isinstance(raw_pinned, (list, set, tuple)) else set()
    ) | set(pending_out_of_band)
    raw_discovered = getattr(tool_registry, "discovered_skills", None)
    raw_disabled = getattr(tool_registry, "disabled_skills", None)
    disabled_set = (
        set(raw_disabled) if isinstance(raw_disabled, (list, set, tuple)) else set()
    )
    saved_skills = (
        set(raw_discovered) - disabled_set
        if isinstance(raw_discovered, (list, set, tuple))
        else set()
    )

    tool_registry.clear_discovered_tools()

    if isinstance(getattr(tool_registry, "_pinned_unlocked_tools", None), set):
        tool_registry._pinned_unlocked_tools.update(pinned_tools)
    if isinstance(getattr(tool_registry, "discovered_skills", None), set):
        tool_registry.discovered_skills.update(saved_skills)

    for t_name in pinned_tools:
        tool_registry.unlock_tool(str(t_name))

    for event in session_log.events:
        if event.kind == "tool":
            for t_name in event.unlocked_tools or []:
                tool_registry.unlock_tool(str(t_name))

    tool_registry.drain_unlock_events()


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
        effective_backend = backend or _cfg.get_active_backend(llm_config, model=effective_model)
        context_limit = (
            context_window
            or _cfg.get_active_context_window(llm_config)
        )
        session_environment = {
            "session_id": session_id,
            "current_workspace": str(workspace_root),
            "context_window_limit": context_limit,
            "active_backend": effective_backend,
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
        current_turn = session_log.latest_turn if session_log and session_log.events else 0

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
        if session_log and getattr(session_log, "events", None):
            approx_tokens = getattr(session_log, "approx_tokens", None)
            if not isinstance(approx_tokens, int):
                from src.agents.history import estimate_tokens as _estimate_msg_tokens

                approx_tokens = sum(
                    _estimate_msg_tokens(
                        {
                            "content": getattr(e, "content", ""),
                            **({"tool_calls": getattr(e, "tool_calls", None)} if getattr(e, "tool_calls", None) else {}),
                        }
                    )
                    for e in session_log.events
                )
        else:
            approx_tokens = 0
        pct = min(100, round((approx_tokens / max(1, context_limit)) * 100))

        turn_telemetry["context_tokens_used"] = approx_tokens
        turn_telemetry["context_utilization_pct"] = f"{pct}%"

        # Git Status Anchor
        branch, dirty_cnt = get_git_status(workspace_root)
        if branch:
            turn_telemetry["git_branch"] = branch
            if dirty_cnt is not None:
                turn_telemetry["git_dirty_files_count"] = dirty_cnt

        # Unlocked Skills
        unlocked = sorted(getattr(tool_registry, "discovered_skills", []))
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
