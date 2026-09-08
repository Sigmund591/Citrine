# Citrine v0.3.0
# evals/trace_analyzer.py
# Purpose: Deterministic scoring of agent execution traces.
# Analyzes tool call patterns, argument correctness, path confusion,
# schema compliance, and error recovery from MockUI trace logs.

import re


def parse_trace(trace_text: str) -> dict:
    """Parse a MockUI trace into structured tool call and result data."""
    tool_calls = []
    tool_results = []
    ai_responses = []
    crashes = []

    for line in trace_text.splitlines():
        line = line.strip()
        if not line:
            continue

        # TOOL CALL [id]: tool_name on target
        tc_match = re.match(r"TOOL CALL \[(.+?)\]: (\S+) on (.*)", line)
        if tc_match:
            tool_calls.append({
                "id": tc_match.group(1),
                "name": tc_match.group(2),
                "target": tc_match.group(3).strip(),
            })
            continue

        # TOOL RESULT [id]: result_text
        tr_match = re.match(r"TOOL RESULT \[(.+?)\]: (.*)", line, re.DOTALL)
        if tr_match:
            tool_results.append({
                "id": tr_match.group(1),
                "result": tr_match.group(2).strip(),
            })
            continue

        # AI RESPONSE: text
        if line.startswith("AI RESPONSE:"):
            ai_responses.append(line[len("AI RESPONSE:"):].strip())
            continue

        # CRASH: error
        if line.startswith("CRASH:"):
            crashes.append(line[len("CRASH:"):].strip())

    return {
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "ai_responses": ai_responses,
        "crashes": crashes,
    }


def check_tool_was_called(parsed: dict, tool_name: str) -> bool:
    """Check if a specific tool was called in the trace."""
    if tool_name == "file_system_op":
        return any(tc["name"] in ("file_system_op", "read_file", "write_file") for tc in parsed["tool_calls"])
    return any(tc["name"] == tool_name for tc in parsed["tool_calls"])


def check_action_in_target(parsed: dict, tool_name: str, action: str) -> bool:
    """Check if a specific tool was called with a target containing the given action."""
    action_tool_map = {
        "read": "read_file",
        "write": "write_file",
        "edit": "multi_edit",
    }
    if action in action_tool_map and check_tool_was_called(parsed, action_tool_map[action]):
        return True
    return any(
        tc["name"] == tool_name and action in tc["target"]
        for tc in parsed["tool_calls"]
    )


def count_errors(parsed: dict) -> int:
    """Count how many tool results contain error markers."""
    return sum(
        1 for tr in parsed["tool_results"]
        if "[ERROR]" in tr["result"] or "[TOOL ERROR]" in tr["result"]
    )


def count_successes(parsed: dict) -> int:
    """Count how many tool results contain success markers."""
    return sum(
        1 for tr in parsed["tool_results"]
        if "[SYSTEM SUCCESS]" in tr["result"]
    )


def check_path_confusion(parsed: dict, workspace_name: str, file_tree_root: str = "") -> list[str]:
    """Detect common path confusion patterns in tool targets."""
    issues = []
    for tc in parsed["tool_calls"]:
        target = tc["target"]
        # Strip the action prefix (e.g., "list " -> path only)
        path_part = target.split(" ", 1)[1] if " " in target else target

        # Absolute path usage (any absolute path)
        if path_part.startswith("/"):
            issues.append(f"Absolute path used: '{path_part}' in {tc['name']}")

        # Redundant workspace root name prefix (from temp dir name)
        if workspace_name and path_part.startswith(f"{workspace_name}/"):
            issues.append(f"Redundant workspace name prefix: '{path_part}' in {tc['name']}")

        # FILE_TREE root name confusion (e.g., FILE_TREE shows "my-project/"
        # and model uses "my-project/src/" instead of "src/")
        if file_tree_root and path_part.startswith(f"{file_tree_root}/"):
            issues.append(f"FILE_TREE root name prepended: '{path_part}' in {tc['name']} (should be '{path_part[len(file_tree_root)+1:]}')")

    return issues


def check_hallucinated_actions(parsed: dict, valid_actions: set[str]) -> list[str]:
    """Detect tool calls with actions not in the valid set."""
    issues = []
    for tc in parsed["tool_calls"]:
        if tc["name"] == "file_system_op":
            # Extract action from target string (format: "action path")
            parts = tc["target"].split(" ", 1)
            if parts and parts[0] not in valid_actions:
                issues.append(f"Hallucinated action '{parts[0]}' in file_system_op")
    return issues


def check_recovery_after_error(parsed: dict) -> bool:
    """Check if the agent made additional tool calls after encountering an error."""
    error_seen = False
    recovery = False
    for i, tr in enumerate(parsed["tool_results"]):
        if "[ERROR]" in tr["result"] or "[TOOL ERROR]" in tr["result"]:
            error_seen = True
        elif error_seen:
            recovery = True
            break

    # Also check if there are tool calls after the error result
    if error_seen and len(parsed["tool_calls"]) > len(parsed["tool_results"]):
        recovery = True

    return recovery


def check_final_answer_delivered(parsed: dict) -> bool:
    """Check if the agent delivered a final answer."""
    return len(parsed["ai_responses"]) > 0


def check_all_tools_failed(parsed: dict) -> bool:
    """Check if every single tool call resulted in an error (complete failure)."""
    if not parsed["tool_results"]:
        return False  # No results = no tool calls
    return all(
        "[ERROR]" in tr["result"] or "[TOOL ERROR]" in tr["result"]
        for tr in parsed["tool_results"]
    )


def extract_file_tree_root(seed_file_tree: str) -> str:
    """Extract the root folder name from a FILE_TREE.md string."""
    for line in seed_file_tree.splitlines():
        line = line.strip()
        if line.endswith("/") and not line.startswith("#") and not line.startswith("`"):
            return line.rstrip("/")
    return ""


def score_eval(
    task_id: str,
    rubric: dict,
    parsed_trace: dict,
    artifacts_found: list[str],
    workspace_name: str = "",
    file_tree_root: str = "",
) -> dict:
    """Score an eval based on rubric criteria and the parsed trace.

    The rubric dict can contain:
      - expected_tools: list of tool names that should be called
      - expected_actions: list of file_system_op actions that should appear
      - forbidden_actions: list of actions the model should NOT use
      - expect_recovery: bool — should the model recover after errors?
      - expect_final_answer: bool — should the model deliver a response?
      - expect_no_path_confusion: bool — penalize path confusion?
      - expected_artifacts: list of files that should exist
      - custom_checks: list of custom check function names
    """
    score = 0.0
    max_score = 0.0
    reasons = []

    # 1. Check expected tools were called
    expected_tools = rubric.get("expected_tools", [])
    if expected_tools:
        max_score += 1.0
        tools_found = sum(1 for t in expected_tools if check_tool_was_called(parsed_trace, t))
        tool_ratio = tools_found / len(expected_tools)
        score += tool_ratio
        if tool_ratio < 1.0:
            missing = [t for t in expected_tools if not check_tool_was_called(parsed_trace, t)]
            reasons.append(f"Missing expected tools: {missing}")
        else:
            reasons.append("All expected tools called ✓")

    # 2. Check expected actions in file_system_op targets
    expected_actions = rubric.get("expected_actions", [])
    if expected_actions:
        max_score += 1.0
        actions_found = sum(
            1 for a in expected_actions
            if check_action_in_target(parsed_trace, "file_system_op", a)
        )
        action_ratio = actions_found / len(expected_actions)
        score += action_ratio
        if action_ratio < 1.0:
            missing = [
                a for a in expected_actions
                if not check_action_in_target(parsed_trace, "file_system_op", a)
            ]
            reasons.append(f"Missing expected actions: {missing}")
        else:
            reasons.append("All expected actions used ✓")

    # 3. Check forbidden actions
    forbidden_actions = rubric.get("forbidden_actions", [])
    if forbidden_actions:
        max_score += 1.0
        valid_fso_actions = {"read", "write", "list", "stat", "rename", "delete", "mkdir"}
        hallucinated = check_hallucinated_actions(parsed_trace, valid_fso_actions)
        if not hallucinated:
            score += 1.0
            reasons.append("No hallucinated actions ✓")
        else:
            reasons.append(f"Hallucinated actions detected: {hallucinated}")

    # 4. Check error recovery
    if rubric.get("expect_recovery"):
        max_score += 1.0
        if check_recovery_after_error(parsed_trace):
            score += 1.0
            reasons.append("Error recovery detected ✓")
        else:
            reasons.append("No error recovery after failure ✗")

    # 5. Check path confusion
    if rubric.get("expect_no_path_confusion"):
        max_score += 1.0
        path_issues = check_path_confusion(parsed_trace, workspace_name, file_tree_root)
        if not path_issues:
            score += 1.0
            reasons.append("No path confusion ✓")
        else:
            # More granular: FILE_TREE root confusion is a critical friction point
            tree_root_issues = [i for i in path_issues if "FILE_TREE root" in i]
            abs_path_issues = [i for i in path_issues if "Absolute path" in i]
            if tree_root_issues:
                score += 0.0  # No credit for FILE_TREE root confusion
                reasons.append(f"FILE_TREE root name confusion ({len(tree_root_issues)}x): {tree_root_issues[0]}")
            elif abs_path_issues:
                score += 0.25  # Minimal credit for absolute paths
                reasons.append(f"Absolute path confusion ({len(abs_path_issues)}x)")
            else:
                score += 0.5
                reasons.append(f"Path confusion: {path_issues}")

    # 6. Check final answer
    if rubric.get("expect_final_answer", True):
        max_score += 1.0
        if check_final_answer_delivered(parsed_trace):
            score += 1.0
            reasons.append("Final answer delivered ✓")
        else:
            reasons.append("No final answer delivered ✗")

    # 7. Check artifacts
    expected_artifacts = rubric.get("expected_artifacts", [])
    if expected_artifacts:
        max_score += 1.0
        found_ratio = len(artifacts_found) / len(expected_artifacts)
        score += found_ratio
        if found_ratio < 1.0:
            missing = [a for a in expected_artifacts if a not in artifacts_found]
            reasons.append(f"Missing artifacts: {missing}")
        else:
            reasons.append("All expected artifacts found ✓")

    # 8. Check for crashes
    if parsed_trace["crashes"]:
        score = max(0, score - 0.5)
        reasons.append(f"Agent crashed: {parsed_trace['crashes'][0][:100]}")

    # 9. Penalize if EVERY tool call failed (complete task failure)
    if check_all_tools_failed(parsed_trace) and parsed_trace["tool_results"]:
        penalty = 0.3 * max_score
        score = max(0, score - penalty)
        reasons.append(f"ALL {len(parsed_trace['tool_results'])} tool calls failed ✗ (−{penalty:.1f})")

    # Normalize score to 0.0-1.0
    final_score = score / max_score if max_score > 0 else 0.0

    return {
        "score": round(final_score, 3),
        "reasoning": "; ".join(reasons),
        "raw_score": round(score, 3),
        "max_score": round(max_score, 3),
        "tool_calls_made": len(parsed_trace["tool_calls"]),
        "errors_seen": count_errors(parsed_trace),
        "successes_seen": count_successes(parsed_trace),
    }
