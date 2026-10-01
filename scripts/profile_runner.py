#!/usr/bin/env python3
"""
Citrine Live Profile Workload Runner
====================================
Simulates a real, end-to-end Citrine workload for live CPU (py-spy) and Memory (mprof) profiling.
Exercises:
1. Workspace indexing and spatial mapping
2. Built-in tool discovery & JSON schema compilation
3. System prompt assembly with PromptBuilder
4. Memory index scanning and deterministic rendering
5. Code intelligence AST parsing and symbol outlining
6. High-throughput token estimation (1,000 evaluations)
7. Session turn serialization and history logging
"""

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.agents.session_log import SessionLog
from src.core import config as citrine_config
from src.core import workspace_manifest
from src.core.workspace import WorkspaceManager
from src.kernel.prompt_builder import PromptBuilder
from src.memory.memory_scribe import MemoryScribe
from src.memory.session_store import (
    clear_session_title_cache,
    list_disk_sessions,
    load_presentation_snapshot,
    save_presentation_snapshot,
)
from src.tools.code_intelligence import ASTManager
from src.tools.tool_executor import discover_builtin_tools, registry
from src.utils.llm_utils import estimate_tokens


async def run_workload(iterations: int = 3):
    for it in range(iterations):
        if iterations > 1:
            print(f"\n--- Workload Iteration {it + 1}/{iterations} ---")

        print("[1/8] Initializing workspace & local file tree...")
        workspace_mgr = WorkspaceManager(ROOT, ROOT)
        workspace_mgr.ensure_critical_system_files()
        workspace_mgr.generate_local_index()

        print("[2/8] Discovering tools and compiling JSON schemas...")
        discover_builtin_tools()
        await registry.initialize(workspace_root=ROOT)
        tools = registry.get_litellm_tools()
        print(f"      Compiled {len(tools)} tool schemas.")

        print("[3/8] Building system master prompts across agent, chat, and plan modes...")
        builder = PromptBuilder()
        for mode in ("agent", "chat", "plan"):
            prompt = builder.build_master_index_prompt(
                workspace_root=ROOT,
                install_dir=ROOT,
                session_id="profile-session-001",
                active_mode=mode,
            )
            assert len(prompt) > 100

        print("[4/8] Rebuilding memory index...")
        MemoryScribe.rebuild_memory_index(ROOT / ".citrine" / "memory", ["domain", "tools", "workflows"])

        print("[5/8] Running AST code outline on high-complexity modules...")
        ast_mgr = ASTManager(ROOT)
        for target in ("src/agents/agent_loop.py", "src/kernel/kernel_adapter.py", "src/tools/registry.py"):
            outline = ast_mgr.get_file_outline(rel_path=target)
            assert len(outline) > 0

        print("[6/8] Stress-testing token estimation (3,000 payloads)...")
        sample_text = (ROOT / "README.md").read_text(encoding="utf-8")
        for _ in range(3000):
            _ = estimate_tokens(sample_text)

        # Session log operations
        log = SessionLog()
        for i in range(100):
            log.append("user", f"Goal step {i}", "2026-09-22 04:00:00", i)
            log.append("assistant", f"Result step {i} with some content", "2026-09-22 04:00:01", i)
        _ = log.to_request(
            system_content="You are Citrine",
            context_window=32768,
            reserve_tokens=4000,
        )

        print("[7/8] Benchmarking session store disk scanning and presentation caching...")
        clear_session_title_cache()
        _ = list_disk_sessions(ROOT)
        session_dir = ROOT / ".citrine" / "sessions" / "profile-session-001"
        session_dir.mkdir(parents=True, exist_ok=True)
        dummy_snapshot = {
            "seq": 1,
            "turns": [
                {
                    "turnNumber": 1,
                    "userMessage": "Task execution",
                    "response": "Done",
                    "workGroup": {"blocks": []},
                }
            ],
            "skill": "core",
            "status": {"state": "idle", "tps": 25.0, "ctxPct": 12.0},
            "tool_budget": {"used": 1, "total": 15},
        }
        try:
            save_presentation_snapshot(ROOT, "profile-session-001", log, dummy_snapshot)
            _ = load_presentation_snapshot(ROOT, "profile-session-001", log)
        finally:
            import shutil
            shutil.rmtree(session_dir, ignore_errors=True)

        print("[8/8] Resolving manifest skills and canonical model backends...")
        manifest = workspace_manifest.load(ROOT)
        for skill in manifest.skills:
            _ = workspace_manifest.resolve_skill_file(skill, ROOT, ROOT)
        for model_candidate in ("qwen3.5_9b_citrine:latest", "gpt-4o", "claude-3-5-sonnet", "gemini-2.5-flash"):
            _ = citrine_config.resolve_backend_for_model(model_candidate)
        _ = citrine_config.get_active_model()

    print("\nLive profile workload completed successfully.")


def main():
    t0 = time.perf_counter()
    asyncio.run(run_workload(iterations=3))
    dt = time.perf_counter() - t0
    print(f"Total workload execution time: {dt:.3f}s")


if __name__ == "__main__":
    main()

