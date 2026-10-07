# Citrine
# evals/judge.py
# Purpose: Deterministic trace evaluator using trace_analyzer.
# Replaces the disabled LLM-as-judge with structured trace analysis.

import json

from evals.trace_analyzer import parse_trace, score_eval


async def evaluate_trace(
    task_id: str,
    task_prompt: str,
    rubric: dict,
    expected_artifacts: list[str],
    trace_text: str,
    artifacts_found: list[str],
    workspace_name: str = "",
    file_tree_root: str = "",
    workspace_root: str | None = None,
) -> dict:
    """Evaluate an agent trace deterministically using trace_analyzer.

    Args:
        task_id: Eval identifier (e.g., 'eval_tree_01').
        task_prompt: The task the agent was given.
        rubric: Structured rubric dict with scoring criteria.
        expected_artifacts: List of files that should exist post-run.
        trace_text: Raw MockUI trace text.
        artifacts_found: List of expected files that actually exist.
        workspace_name: Name of the workspace folder (for path confusion checks).
        workspace_root: Absolute path to the task workspace; required by
            the `workspace_content` rubric criterion for ground-truth file reads.

    Returns:
        dict with score (0.0–1.0), reasoning, and diagnostic data.
    """
    parsed = parse_trace(trace_text)
    result = score_eval(
        task_id,
        rubric,
        parsed,
        artifacts_found,
        workspace_name,
        file_tree_root,
        workspace_root=workspace_root,
    )
    result["task_id"] = task_id
    result["task"] = task_prompt
    return result


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python judge.py <trace_file>")
        sys.exit(1)

    trace_file = sys.argv[1]
    with open(trace_file, "r") as f:
        trace_text = f.read()

    parsed = parse_trace(trace_text)
    print(json.dumps(parsed, indent=2))
