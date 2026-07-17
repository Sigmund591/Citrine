# Citrine v0.2.0
# evals/run_evals.py
# Version: 1
# Purpose: Test harness for running agent evaluations and tracing execution.

import asyncio
import json
import os
import sys
import tempfile
from unittest.mock import AsyncMock, Mock
from pathlib import Path

# Add the project root to the python path so we can import src
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.kernel.kernel_adapter import KernelAdapter
from src.agents.agent_loop import ReActAgent
from src.agents.session_log import SessionLog
from src.tools.tool_executor import registry, discover_builtin_tools, ToolExecutor
from src.kernel.prompt_builder import PromptBuilder

# Load tools into registry
discover_builtin_tools()

class MockUI:
    """Headless UI stub that satisfies the AgentUIBridge protocol.
    
    Every protocol method is explicitly defined so Pyright can verify
    conformance without __getattr__ interference.
    """
    def __init__(self):
        self.trace = []

    # ── Notifications ────────────────────────────────────────────────────
    def info(self, msg: str) -> None: pass
    def warn(self, msg: str) -> None: pass
    def error(self, msg: str) -> None: pass

    # ── Status ───────────────────────────────────────────────────────────
    def update_status(self, state=None, tps=None, ctx_pct=None) -> None: pass
    def set_turn(self, turn_id: str, skill: str) -> None: pass
    def update_tool_budget(self, used: int, total: int) -> None: pass

    # ── Turn lifecycle ───────────────────────────────────────────────────
    def prepare_turn(self, turn_number: int = 0) -> None: pass

    def present_turn_response(self, content: str, title: str = "Agent", next_steps=None) -> None:
        self.trace.append(f"AI RESPONSE: {content}")
        print(f"AI RESPONSE: {content}")

    # ── Crash recovery ───────────────────────────────────────────────────
    def end_work_group(self, strip_last_response: bool = True) -> None: pass

    # ── Backward-compatible alias ────────────────────────────────────────
    def mount_agent_response(self, content: str, title: str = "Agent", next_steps=None, fake_stream_chunk_size: int = 0) -> None:
        self.trace.append(f"AI RESPONSE: {content}")
        print(f"AI RESPONSE: {content}")

    # ── Telemetry ────────────────────────────────────────────────────────
    def print_simple_telemetry(self, telemetry: dict) -> None: pass

    # ── Tool terminals ───────────────────────────────────────────────────
    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        self.trace.append(f"TOOL CALL [{tool_call_id}]: {tool_name} on {target}")
        print(f"TOOL CALL [{tool_call_id}]: {tool_name} on {target}")

    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        self.trace.append(f"TOOL RESULT [{tool_call_id}]: {text}")
        print(f"TOOL RESULT [{tool_call_id}]: {text}")

    def print_tool_call(self, tool_name: str, target: str, status: str = "success") -> None: pass

    # ── Directory tree ───────────────────────────────────────────────────
    def print_directory_tree(self, path: str, content: str) -> None: pass

    # ── Streaming panels ─────────────────────────────────────────────────
    def stream_begin(self, title: str, kind: str = "agent", style: str = "accent") -> None: pass
    def stream_chunk(self, chunk: str) -> None: pass
    def stream_finalize(self) -> None: pass

class MockScribe:
    def __init__(self, workspace_root):
        self.session_id = "eval_session"
        self.workspace_root = Path(workspace_root)
        
    async def append_message(self, msg):
        pass
        
    def get_context(self):
        return []
        
    def create_turn_context(self, turn_id):
        turn_dir = self.workspace_root / ".citrine" / "memory" / "turns" / turn_id
        turn_dir.mkdir(parents=True, exist_ok=True)
        return turn_dir
        
    async def write_turn(self, *args, **kwargs):
        pass

    async def log_raw_request(self, *args, **kwargs):
        pass

    async def log_raw_response(self, *args, **kwargs):
        pass

    async def write_artifact(self, safe_name, content, dest_path):
        out_path = Path(dest_path) / safe_name
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            f.write(content)
        return str(out_path)

async def run_task(task_obj, model_name=None):
    task_id = task_obj["id"]
    task_prompt = task_obj["task"]
    rubric = task_obj["rubric"]
    expected_artifacts = task_obj["expected_artifacts"]
    
    print(f"\n======================================")
    print(f"Running Eval: {task_id}")
    if model_name:
        print(f"Model: {model_name}")
    print(f"Task: {task_prompt}")
    print(f"======================================")
    
    with tempfile.TemporaryDirectory() as temp_dir:
        # Change working directory to the isolated sandbox
        os.chdir(temp_dir)
        print(f"Sandbox created at {temp_dir}")
        
        # Setup Harness
        ui = MockUI()
        scribe = MockScribe(temp_dir)
        kernel = KernelAdapter()
        
        if model_name:
            kernel.config["citrine_model"] = model_name
        kernel.config["turn_max_iterations"] = 10
            
        agent = ReActAgent(
            kernel=kernel,
            ui=ui,
            scribe=scribe, # type: ignore
            tool_registry=registry
        )
        
        from datetime import datetime

        session_log = SessionLog()
        session_log.append(
            "user", task_prompt, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 1
        )

        workspace_root = Path(temp_dir)
        install_dir = Path(__file__).resolve().parent.parent
        executor = ToolExecutor(workspace_root, install_dir, kernel)
        executor.session_id = scribe.session_id

        try:
            await agent.execute_turn(
                session_log=session_log,
                prompt_builder=PromptBuilder(),
                tool_executor=executor,
                turn_count=1,
                workspace_root=workspace_root,
                install_dir=install_dir
            )
        except Exception as e:
            print(f"Agent crashed: {e}")
            ui.trace.append(f"CRASH: {e}")
            
        # Verify artifacts
        artifacts_found = []
        for artifact in expected_artifacts:
            if os.path.exists(artifact):
                artifacts_found.append(artifact)
                
        # Run Evaluation
        trace_text = "\n".join(ui.trace)
        
        # Save trace
        trace_file = f"/tmp/{task_id}_trace.txt"
        with open(trace_file, "w") as f:
            f.write(trace_text)
            
        print(f"\n--- EVALUATING TRACE ---")
        from evals.judge import evaluate_trace
        result = await evaluate_trace(task_prompt, rubric, expected_artifacts, trace_text, artifacts_found)
        
        print(f"Result for {task_id}: {result}")
        return result

async def main(model_name=None):
    dataset_path = Path(__file__).parent / "dataset.json"
    with open(dataset_path) as f:
        dataset = json.load(f)
        
    results = {}
    total_score = 0
    
    for task_obj in dataset:
        res = await run_task(task_obj, model_name=model_name)
        results[task_obj["id"]] = res
        score = res.get("score", 0.0)
        if isinstance(score, (int, float)):
            total_score += score
        
    print(f"\n======================================")
    print(f"EVALUATION SUMMARY ({model_name or 'default model'})")
    print(f"Total Score: {total_score}/{len(dataset)}")
    for tid, res in results.items():
        print(f"{tid}: {res['score']} - {res['reasoning']}")
        
if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(main(model))
