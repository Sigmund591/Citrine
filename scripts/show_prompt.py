#!/usr/bin/env python3
# Citrine v0.3.0
# scripts/show_prompt.py
# Purpose: Inspect system prompts, environment telemetry, tool schemas, and session message stacks.

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

# Add project root to sys.path
project_root = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(project_root))

from src.kernel.prompt_builder import PromptBuilder
from src.tools.tool_executor import registry, discover_builtin_tools
from src.agents.session_log import SessionLog
from src.memory.memory_scribe import MemoryScribe
from src.agents.turn_bootstrap import bootstrap_turn


async def main():
    parser = argparse.ArgumentParser(description="Inspect Citrine system prompts, environment telemetry, and tool schemas.")
    parser.add_argument("--session", type=str, default="", help="Session ID to inspect (e.g. 20260813_022334).")
    parser.add_argument("--mode", type=str, default="agent", choices=["agent", "chat", "plan"], help="Active agent mode.")
    args = parser.parse_args()

    workspace_root = Path.cwd()
    install_dir = project_root

    # Discover all built-in tools and workspace skills
    discover_builtin_tools()
    await registry.initialize(workspace_root)

    # Determine session ID
    session_id = args.session.strip()
    if not session_id:
        sessions_dir = workspace_root / ".citrine" / "sessions"
        if sessions_dir.exists():
            existing = sorted([d.name for d in sessions_dir.iterdir() if d.is_dir()])
            if existing:
                session_id = existing[-1]

    if not session_id:
        session_id = "preview_session"

    print("=" * 80)
    print(f" Citrine Prompt & Tool Inspector | Workspace: {workspace_root.name}")
    print(f" Session ID: {session_id} | Mode: {args.mode}")
    print("=" * 80)

    # Create Scribe and SessionLog
    scribe = MemoryScribe(workspace_root, session_id)
    session_log = SessionLog()

    # Load session log if session exists
    session_dir = workspace_root / ".citrine" / "sessions" / session_id
    turns_dir = session_dir / "turns"
    if turns_dir.exists():
        turn_subdirs = sorted([d for d in turns_dir.iterdir() if d.is_dir()], key=lambda x: x.name)
        for td in turn_subdirs:
            chat_json = td / "chat_history.json"
            if chat_json.exists():
                try:
                    loaded = SessionLog.from_disk(chat_json)
                    session_log.events.extend(loaded.events)
                except Exception:
                    pass

    builder = PromptBuilder()
    turn_setup = await bootstrap_turn(
        scribe=scribe,
        tool_registry=registry,
        session_log=session_log,
        prompt_builder=builder,
        user_goal="Prompt inspection preview",
        workspace_root=workspace_root,
        install_dir=install_dir,
        session_id=session_id,
        active_mode=args.mode,
    )

    print("\n" + "─" * 35 + " SYSTEM PROMPT " + "─" * 35)
    print(turn_setup.system_content)
    print("─" * 85)

    litellm_tools = registry.get_litellm_tools()
    print("\n" + "─" * 30 + f" TOOL SCHEMAS ({len(litellm_tools)} Registered) " + "─" * 30)
    print(json.dumps(litellm_tools, indent=2))
    print("─" * 85)

    if session_log.events:
        print("\n" + "─" * 30 + f" SESSION HISTORY ({len(session_log.events)} Events) " + "─" * 30)
        for idx, event in enumerate(session_log.events, start=1):
            role_tag = event.kind.upper()
            content_preview = event.content
            if len(content_preview) > 200:
                content_preview = content_preview[:197] + "..."
            print(f"[{idx:02d}] {role_tag:10s} | Turn {event.turn} | {content_preview}")
        print("─" * 85)


if __name__ == "__main__":
    asyncio.run(main())
