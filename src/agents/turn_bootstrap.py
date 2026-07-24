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
from pathlib import Path
from typing import Any, Optional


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
        from datetime import datetime, timezone
        import yaml
        
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        current_turn = session_log.events[-1].turn if session_log.events else 0
        
        scratchpad_data = {
            "current_time": now_iso,
            "current_turn": current_turn,
            "session_id": session_id
        }
        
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
