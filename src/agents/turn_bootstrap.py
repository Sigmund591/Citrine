# Citrine v0.2.0
# src/agents/turn_bootstrap.py
# Purpose: Single entry point for all pre-loop per-turn setup.
#
# Owns:
#   - Turn directory creation (delegates to MemoryScribe.create_turn_context).
#   - Tool-unlock replay from session history (security/access-control policy).
#   - Draining stale unlock events after replay.
#   - Semantic memory auto-injection (Level 3 RAG into the system prompt).
#   - System prompt assembly (delegates to PromptBuilder).
#
# Does NOT own:
#   - The ReAct iteration loop (agent_loop.py).
#   - Binding session state on ToolExecutor (caller's responsibility).
#   - Prompt policy text (prompt_builder.py + .citrine/prompts/ files).

import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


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
    injected_memory: bool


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


async def bootstrap_turn(
    scribe: Any,
    tool_registry: Any,
    session_log: Any,
    prompt_builder: Any,
    semantic_manager: Optional[Any],
    user_goal: str,
    *,
    workspace_root: Path,
    install_dir: Path,
    session_id: Optional[str],
    active_mode: str,
    semantic_top_k: int,
    ui: Optional[Any] = None,
) -> TurnSetup:
    """Single entry point for all pre-loop setup.

    Creates the turn directory, replays tool unlocks, assembles the system
    prompt, and runs Level 3 semantic auto-injection. Returns a `TurnSetup`
    the caller uses to bind session state and start `run_loop`.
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
            "current_turn": current_turn,
            "session_id": session_id,
        }

        # Surface the tokenless idle gap since the last activity of any kind, so
        # the model can perceive "the user was away a while" — the one temporal
        # signal the token-clock cannot recover. Measured in the events' own
        # naive-local clock (see _humanize_idle_gap).
        if session_log.events:
            gap_threshold = int(_cfg.get("agent.gap_annotation_threshold_seconds", 900))
            idle = _humanize_idle_gap(
                session_log.events[-1].timestamp, datetime.now(), gap_threshold
            )
            if idle:
                scratchpad_data["time_since_last_activity"] = idle
        
        session_dir = workspace_root / ".citrine" / "sessions" / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        scratchpad_path = session_dir / "scratchpad.yaml"
        with open(scratchpad_path, "w", encoding="utf-8") as f:
            yaml.dump(scratchpad_data, f, default_flow_style=False, sort_keys=False)

    system_content = prompt_builder.build_master_index_prompt(
        workspace_root,
        install_dir,
        required_context=[],
        session_id=session_id,
        active_mode=active_mode,
    )

    # Level 3: Semantic Auto-Injection — invisible to the user, runs every turn.
    injected_memory = False
    if len(user_goal) > 5 and semantic_manager is not None:
        if ui is not None:
            ui.update_status(state="Searching Memory...")
        semantic_results = await semantic_manager.search(user_goal, top_k=semantic_top_k)
        if not semantic_results.startswith("Error") and not semantic_results.startswith(
            "No semantic results"
        ):
            system_content += (
                f"\n\n<semantic_memory_injection>\n{semantic_results}\n</semantic_memory_injection>"
            )
            injected_memory = True

    return TurnSetup(
        turn_id=turn_id,
        turn_dir=turn_dir,
        tool_results_dir=tool_results_dir,
        system_content=system_content,
        injected_memory=injected_memory,
    )
