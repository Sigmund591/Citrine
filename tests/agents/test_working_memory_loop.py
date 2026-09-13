# Citrine v0.3.0
# tests/agents/test_working_memory_loop.py
# Purpose: End-to-end tests for working memory per-iteration injection,
#          tool budget exemption, and lifecycle wiping.

import json
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from src.agents.agent_loop import ReActAgent, TurnBudget
from src.agents.session_log import SessionLog
from src.agents.stagnation import StagnationDetector
from src.tools.workspace_context import WorkspaceContext
import src.tools.workspace_context as wc
from src.tools.tool_executor import registry, discover_builtin_tools

TS = "2026-09-12 12:00:00"


def _setup_agent_and_workspace(tmp_path: Path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    session_id = "test-session-loop"
    session_dir = workspace_root / ".citrine" / "sessions" / session_id
    session_dir.mkdir(parents=True, exist_ok=True)

    # Initialize tool executor
    wc_ctx = WorkspaceContext(workspace_root, workspace_root)
    wc_ctx.bind_session(session_id)
    wc._executor = wc_ctx

    discover_builtin_tools()

    kernel = MagicMock()
    kernel.config = {"citrine_model": "test-model"}
    ui = MagicMock()

    scribe = MagicMock()
    scribe.session_id = session_id
    scribe.session_dir = session_dir
    scribe.workspace_root = workspace_root
    scribe.write_turn = AsyncMock()
    scribe.log_raw_request = AsyncMock()
    scribe.log_raw_response = AsyncMock()
    scribe.archive_if_large = AsyncMock(side_effect=lambda name, res, *args: res)

    agent = ReActAgent(
        kernel=kernel,
        ui=ui,
        scribe=scribe,
        tool_registry=registry,
    )
    return agent, scribe, session_dir, wc_ctx


@pytest.mark.asyncio
async def test_working_memory_injected_on_next_iteration(tmp_path: Path):
    """Writing to working memory on iteration N must appear in system_content on iteration N+1."""
    agent, scribe, session_dir, _ = _setup_agent_and_workspace(tmp_path)
    session_log = SessionLog()
    telemetry = MagicMock()

    captured_requests = []

    async def fake_stream_response(kernel_request):
        captured_requests.append(kernel_request)
        if len(captured_requests) == 1:
            # Iteration 1: call update_working_memory
            tc = [
                {
                    "id": "call_wm",
                    "type": "function",
                    "function": {
                        "name": "update_working_memory",
                        "arguments": json.dumps({"content": "Hypothesis: database index missing", "mode": "append"}),
                    },
                }
            ]
            return "Taking notes", {}, tc, "", "Taking notes"
        else:
            # Iteration 2: call final_answer
            tc = [
                {
                    "id": "call_fa",
                    "type": "function",
                    "function": {
                        "name": "final_answer",
                        "arguments": json.dumps({"content": "Analysis complete."}),
                    },
                }
            ]
            return "Done", {}, tc, "", "Done"

    agent.stream_handler.stream_response = AsyncMock(side_effect=fake_stream_response)

    await agent.run_loop(
        turn_id="turn-1",
        turn_dir=session_dir / "turns" / "turn_1",
        user_goal="Investigate database latency",
        telemetry=telemetry,
        session_log=session_log,
        system_content="Core System Instructions.",
    )

    assert len(captured_requests) == 2

    # First iteration should NOT contain <working_memory>
    req1_system = captured_requests[0].messages[0]["content"]
    assert "<working_memory>" not in req1_system

    # Second iteration MUST contain <working_memory> with the content from iteration 1
    req2_system = captured_requests[1].messages[0]["content"]
    assert "<working_memory>" in req2_system
    assert "Hypothesis: database index missing" in req2_system
    assert "</working_memory>" in req2_system


@pytest.mark.asyncio
async def test_budget_exemption_for_working_memory_and_plan(tmp_path: Path):
    """update_working_memory and plan must NOT increment budget.tools_used."""
    agent, scribe, session_dir, _ = _setup_agent_and_workspace(tmp_path)
    session_log = SessionLog()
    budget = TurnBudget(soft_limit=15, hard_limit=30, tools_used=0)
    stagnation = StagnationDetector()

    # 1. update_working_memory call
    tc_wm = [
        {
            "id": "call_wm",
            "type": "function",
            "function": {
                "name": "update_working_memory",
                "arguments": json.dumps({"content": "Note 1", "mode": "append"}),
            },
        }
    ]
    await agent._dispatch_tool_calls(
        session_log, tc_wm, "clean", budget, stagnation, 0, TS, 1, "turn-1"
    )
    assert budget.tools_used == 0, "update_working_memory must not consume tool budget"

    # 2. plan call
    tc_plan = [
        {
            "id": "call_plan",
            "type": "function",
            "function": {
                "name": "plan",
                "arguments": json.dumps({"content": "# Step 1\nInvestigate"}),
            },
        }
    ]
    await agent._dispatch_tool_calls(
        session_log, tc_plan, "clean", budget, stagnation, 1, TS, 1, "turn-1"
    )
    assert budget.tools_used == 0, "plan must not consume tool budget"

    # 3. Regular tool call (e.g. read_file) MUST increment budget
    (tmp_path / "workspace" / "sample.txt").write_text("hello", encoding="utf-8")
    tc_read = [
        {
            "id": "call_read",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": json.dumps({"path": "sample.txt"}),
            },
        }
    ]
    await agent._dispatch_tool_calls(
        session_log, tc_read, "clean", budget, stagnation, 2, TS, 1, "turn-1"
    )
    assert budget.tools_used == 1, "regular tool call must increment tool budget"


@pytest.mark.asyncio
async def test_lifecycle_clear_wipes_working_memory(tmp_path: Path):
    """TUI action_clear_chat and Web handle_command('/clear') must empty working_memory.md."""
    agent, scribe, session_dir, _ = _setup_agent_and_workspace(tmp_path)
    wm_file = session_dir / "working_memory.md"
    wm_file.write_text("Active hypotheses to clear", encoding="utf-8")
    assert wm_file.read_text(encoding="utf-8") == "Active hypotheses to clear"

    # Test web session clear
    from web.session import WebSession
    from web.bridge import WebUIBridge

    ws = WebSession("test-ws-session")
    ws.scribe = scribe
    handled = ws.handle_command("/clear")
    assert handled is True
    assert wm_file.read_text(encoding="utf-8") == ""

    # Re-populate
    wm_file.write_text("More active hypotheses", encoding="utf-8")

    # Test main app action_clear_chat
    from main import CitrineOS
    app = CitrineOS()
    app.scribe = scribe
    app.action_clear_chat(notify=False)
    assert wm_file.read_text(encoding="utf-8") == ""
