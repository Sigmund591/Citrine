# Citrine
# evals/run_evals.py
# Purpose: Test harness for running agent evaluations with workspace seeding
#          and FILE_TREE injection. Supports per-model runs.

import asyncio
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# Add the project root to the python path so we can import src
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agents.agent_loop import ReActAgent
from src.agents.llm_adapter import LLMAdapter
from src.agents.prompt_builder import PromptBuilder
from src.agents.session_log import SessionLog
from src.tools.registry import discover_builtin_tools, registry
from src.tools.workspace_context import WorkspaceContext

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

    def present_turn_response(self, content: str, title: str = "Agent", next_steps=None, telemetry=None) -> None:
        self.trace.append(f"AI RESPONSE: {content}")
        print(f"AI RESPONSE: {content[:200]}...")

    # ── Crash recovery ───────────────────────────────────────────────────
    def end_work_group(self, strip_last_response: bool = True) -> None: pass


    # ── Telemetry ────────────────────────────────────────────────────────
    def print_simple_telemetry(self, telemetry: dict) -> None: pass

    # ── Tool terminals ───────────────────────────────────────────────────
    def create_streaming_terminal(self, tool_call_id: str, tool_name: str, target: str) -> None:
        self.trace.append(f"TOOL CALL [{tool_call_id}]: {tool_name} on {target}")
        print(f"  TOOL CALL [{tool_call_id}]: {tool_name} on {target}")

    def stream_to_terminal(self, tool_call_id: str, text: str) -> None:
        self.trace.append(f"TOOL RESULT [{tool_call_id}]: {text}")
        # Only print first 150 chars of tool results to keep output manageable
        display = text[:150] + "..." if len(text) > 150 else text
        print(f"  TOOL RESULT [{tool_call_id}]: {display}")

    def print_tool_call(self, tool_name: str, target: str, status: str = "success", tool_call_id: str = "", tps=None, elapsed_ms=None) -> None: pass

    # ── Approval gate (Human-in-the-Loop) ────────────────────────────────
    def request_tool_approval(
        self,
        tool_call_id: str,
        tool_name: str,
        target: str,
        arguments: dict,
        diff: str | None = None,
    ) -> None:
        pass

    async def wait_for_approval(self, tool_call_id: str) -> str:
        return "approve"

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

    def rebuild_index(self):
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

    async def archive_if_large(self, tool_name, result, output_folder, max_chars):
        """Inline archival stub — returns truncated result if over budget."""
        if len(result) > max_chars:
            return result[:max_chars] + f"\n[TRUNCATED — {len(result)} total chars]"
        return result


def seed_workspace(temp_dir: str, seed_files: dict, seed_file_tree: str | None = None):
    """Create seed files and optional FILE_TREE.md in the workspace."""
    workspace = Path(temp_dir)

    for rel_path, content in seed_files.items():
        file_path = workspace / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

    citrine_dir = workspace / ".citrine"
    citrine_dir.mkdir(parents=True, exist_ok=True)

    if seed_file_tree:
        (citrine_dir / "FILE_TREE.md").write_text(seed_file_tree, encoding="utf-8")

    # Copy the real workspace.yaml so models can discover and load skills
    # (e.g., code-intelligence unlocks patch_file/apply_edits)
    real_manifest = Path(__file__).resolve().parent.parent / ".citrine" / "workspace.yaml"
    if real_manifest.exists():
        import shutil
        shutil.copy2(real_manifest, citrine_dir / "workspace.yaml")


async def run_task(task_obj: dict, model_name: str | None = None) -> dict:
    task_id = task_obj["id"]
    task_prompt = task_obj["task"]
    rubric = task_obj.get("rubric", {})
    _rubric_text = task_obj.get("rubric_text", "")
    expected_artifacts = task_obj.get("expected_artifacts", [])
    seed_files = task_obj.get("seed_files", {})
    seed_file_tree = task_obj.get("seed_file_tree")
    category = task_obj.get("category", "unknown")

    print(f"\n{'='*60}")
    print(f"EVAL: {task_id} [{category}]")
    if model_name:
        print(f"MODEL: {model_name}")
    print(f"TASK: {task_prompt}")
    print(f"{'='*60}")

    with tempfile.TemporaryDirectory(prefix="citrine_eval_") as temp_dir:
        # Seed workspace
        seed_workspace(temp_dir, seed_files, seed_file_tree)
        print(f"  Workspace: {temp_dir}")

        if seed_files:
            print(f"  Seeded {len(seed_files)} files")
        if seed_file_tree:
            print("  FILE_TREE.md injected")

        workspace_root = Path(temp_dir)
        install_dir = Path(__file__).resolve().parent.parent

        # Initialize the process-wide WorkspaceContext for this task's workspace.
        # Without this, every tool call fails with "WorkspaceContext not initialized".
        WorkspaceContext(workspace_root=workspace_root, install_dir=install_dir)
        # Reset per-session capability state so an unlock in task N does not leak into N+1.
        registry.clear_discovered_tools()

        # Setup harness
        ui = MockUI()
        scribe = MockScribe(temp_dir)
        llm = LLMAdapter()

        if model_name:
            # Force Ollama backend for local models (the user's config.yaml
            # may have backend=openrouter, which rejects local model names).
            forced_backend = (
                "ollama"
                if any(tag in model_name for tag in ("citrine:", "ornith", "gemma4", "qwen"))
                else None
            )
            from src.core.config import apply_model_selection

            apply_model_selection(llm.config, model=model_name, backend=forced_backend)
            if forced_backend:
                llm.set_backend(forced_backend)

        # Conservative budgets for evals
        llm.config["turn_max_iterations"] = 10
        llm.config["turn_tool_budget"] = 8
        llm.config["turn_hard_tool_budget"] = 16

        agent = ReActAgent(
            llm=llm,
            ui=ui,
            scribe=scribe, # type: ignore
            tool_registry=registry
        )

        session_log = SessionLog()
        session_log.append(
            "user", task_prompt, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 1
        )

        try:
            await agent.execute_turn(
                session_log=session_log,
                prompt_builder=PromptBuilder(),
                turn_count=1,
                workspace_root=workspace_root,
                install_dir=install_dir,
            )
        except Exception as e:
            print(f"  AGENT CRASHED: {e}")
            ui.trace.append(f"CRASH: {e}")

        # Verify artifacts
        artifacts_found = []
        for artifact in expected_artifacts:
            artifact_path = workspace_root / artifact
            if artifact_path.exists():
                artifacts_found.append(artifact)

        # Run evaluation
        trace_text = "\n".join(ui.trace)

        # Save trace for debugging
        evals_dir = Path(__file__).parent
        traces_dir = evals_dir / "traces"
        traces_dir.mkdir(exist_ok=True)
        model_slug = (model_name or "default").replace("/", "_").replace(":", "_")
        trace_file = traces_dir / f"{task_id}_{model_slug}.txt"
        trace_file.write_text(trace_text, encoding="utf-8")

        # Score
        from evals.judge import evaluate_trace
        from evals.trace_analyzer import extract_file_tree_root
        file_tree_root = extract_file_tree_root(seed_file_tree) if seed_file_tree else ""
        result = await evaluate_trace(
            task_id=task_id,
            task_prompt=task_prompt,
            rubric=rubric,
            expected_artifacts=expected_artifacts,
            trace_text=trace_text,
            artifacts_found=artifacts_found,
            workspace_name=workspace_root.name,
            file_tree_root=file_tree_root,
            workspace_root=str(workspace_root),
        )

        result["category"] = category
        result["model"] = model_name or "default"

        score_display = f"{result['score']:.1%}"
        print(f"\n  SCORE: {score_display} ({result['raw_score']}/{result['max_score']})")
        print(f"  TOOLS: {result['tool_calls_made']} calls, {result['errors_seen']} errors, {result['successes_seen']} successes")
        print(f"  REASON: {result['reasoning']}")

        return result


async def main(model_name: str | None = None):
    dataset_path = Path(__file__).parent / "dataset.json"
    with open(dataset_path) as f:
        dataset = json.load(f)

    results = {}
    category_scores: dict[str, list[float]] = {}
    total_score = 0.0

    for task_obj in dataset:
        res = await run_task(task_obj, model_name=model_name)
        results[task_obj["id"]] = res
        score = res.get("score", 0.0)
        if isinstance(score, (int, float)):
            total_score += score

        cat = res.get("category", "unknown")
        if cat not in category_scores:
            category_scores[cat] = []
        category_scores[cat].append(score)

    # Summary
    model_display = model_name or "default model"
    print(f"\n{'='*60}")
    print(f"EVALUATION SUMMARY: {model_display}")
    print(f"{'='*60}")
    print(f"Overall: {total_score:.1f}/{len(dataset)} ({total_score/len(dataset):.1%})")
    print()

    # Per-category breakdown
    for cat, scores in sorted(category_scores.items()):
        avg = sum(scores) / len(scores) if scores else 0
        print(f"  {cat}: {avg:.1%} avg ({len(scores)} evals)")

    print()
    for tid, res in results.items():
        icon = "✓" if res["score"] >= 0.8 else ("~" if res["score"] >= 0.5 else "✗")
        print(f"  {icon} {tid}: {res['score']:.1%} — {res['reasoning'][:100]}")

    # Save results
    evals_dir = Path(__file__).parent
    results_dir = evals_dir / "results"
    results_dir.mkdir(exist_ok=True)

    model_slug = (model_name or "default").replace("/", "_").replace(":", "_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_file = results_dir / f"{model_slug}_{timestamp}.json"

    report = {
        "model": model_display,
        "timestamp": timestamp,
        "overall_score": round(total_score / len(dataset), 3),
        "total_evals": len(dataset),
        "category_averages": {
            cat: round(sum(scores) / len(scores), 3)
            for cat, scores in category_scores.items()
        },
        "results": results,
    }

    result_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nResults saved to: {result_file}")

    return report


if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(main(model))
