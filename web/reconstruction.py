# Citrine v0.5.0
# web/reconstruction.py
# Purpose: Reconstructs high-level Web UI turns from raw SessionLog/TurnEvent streams.
#

import json
import re
from typing import Any

from src.agents.tool_target import resolve_target


def reconstruct_turns_from_events(events: list[Any]) -> list[dict[str, Any]]:
    """Convert raw session events (TurnEvent or dict) into the Turn structure expected by the Web UI.

    Processes sequential events across turns and aggregates them into:
      - turnNumber: int
      - userMessage: str
      - workGroup: { blocks: list[dict], finalized: bool }
      - response: { content: str, title: str, nextSteps: list[str] } | None
    """
    turns: dict[int, dict[str, Any]] = {}
    tool_args: dict[str, dict] = {}

    for raw_event in events:
        if hasattr(raw_event, "to_dict"):
            event = raw_event.to_dict()
        elif isinstance(raw_event, dict):
            event = raw_event
        else:
            continue

        turn_num = event.get("turn", 1)
        if turn_num not in turns:
            turns[turn_num] = {
                "turnNumber": turn_num,
                "userMessage": "",
                "workGroup": {"blocks": [], "finalized": True},
                "response": None,
            }
        turn = turns[turn_num]
        kind = event.get("kind")
        content = event.get("content", "")

        if kind == "user":
            if content.strip().startswith("<system_notice>"):
                clean_text = re.sub(r"^<system_notice>\n?", "", content.strip())
                clean_text = re.sub(r"\n?</system_notice>$", "", clean_text)
                turn["workGroup"]["blocks"].append({
                    "kind": "notice",
                    "text": clean_text,
                    "level": "info",
                })
            else:
                turn["userMessage"] = content

        elif kind == "assistant":
            thinking = event.get("thinking")
            if not thinking and "<think>" in content and "</think>" in content:
                think_match = re.search(r"<think>([\s\S]*?)</think>", content)
                if think_match:
                    thinking = think_match.group(1).strip()
                    content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()

            if thinking and str(thinking).strip():
                thinking_text = str(thinking).strip()
                already_has_thinking = any(
                    b.get("kind") == "thinking" and b.get("content") == thinking_text
                    for b in turn["workGroup"]["blocks"]
                )
                if not already_has_thinking:
                    turn["workGroup"]["blocks"].append({
                        "kind": "thinking",
                        "title": "Thinking",
                        "content": thinking_text,
                        "finalized": True,
                    })

            tool_calls = event.get("tool_calls", []) or []
            has_final_answer = False
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                args_str = fn.get("arguments", "{}")
                try:
                    args = json.loads(args_str) if isinstance(args_str, str) else args_str
                except (json.JSONDecodeError, TypeError, ValueError):
                    args = {}
                if name == "final_answer":
                    has_final_answer = True
                    turn["response"] = {
                        "content": args.get("content", ""),
                        "title": "Citrine",
                        "nextSteps": args.get("next_steps", []),
                    }
                else:
                    target = resolve_target(args, tool_name=name)
                    tc_id = tc.get("id", "")
                    if tc_id:
                        tool_args[tc_id] = args if isinstance(args, dict) else {}
                    tool_block: dict[str, Any] = {
                        "kind": "tool",
                        "toolCallId": tc_id,
                        "name": name,
                        "target": target,
                        "stdout": "",
                        "status": "running",
                    }
                    if name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                        tool_block["approval"] = {
                            "arguments": tool_args.get(tc_id, {}),
                            "decision": "pending",
                        }
                    turn["workGroup"]["blocks"].append(tool_block)

            if content.strip() and not has_final_answer:
                if not tool_calls:
                    if turn["response"] is None:
                        turn["response"] = {
                            "content": content,
                            "title": "Citrine",
                            "nextSteps": [],
                        }
                    elif not turn["response"].get("content"):
                        turn["response"]["content"] = content
                else:
                    turn["workGroup"]["blocks"].append({
                        "kind": "agent",
                        "title": "Citrine",
                        "style": "default",
                        "content": content,
                        "finalized": True,
                    })
            elif content.strip() and has_final_answer and turn["response"] is None:
                turn["response"] = {
                    "content": content,
                    "title": "Citrine",
                    "nextSteps": [],
                }

        elif kind == "tool":
            tc_id = str(event.get("tool_call_id") or "")
            t_name = event.get("name")
            if t_name != "final_answer":
                matched = False
                for b in turn["workGroup"]["blocks"]:
                    if b.get("kind") == "tool" and b.get("toolCallId") == tc_id:
                        b["stdout"] = content
                        stripped_content = content.strip()
                        is_err = (
                            stripped_content.startswith((
                                "[TOOL ERROR]",
                                "[ERROR]",
                                "[SYSTEM NOTICE] <error>",
                            ))
                            or "[TOOL SKIPPED]" in content
                        )
                        b["status"] = "error" if is_err else "success"

                        tool_name = b.get("name") or t_name
                        if tool_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                            is_rejected = "[TOOL SKIPPED]" in content
                            diff = None
                            diff_match = re.search(r"```diff\n([\s\S]*?)\n```", content)
                            if diff_match:
                                diff = diff_match.group(1)
                            elif tool_name == "write_file" and "[SYSTEM SUCCESS: NEW FILE" in content:
                                if not b["target"].endswith("new !"):
                                    b["target"] = f"{b['target']} new !".strip()
                                file_body = re.sub(
                                    r"^\[SYSTEM SUCCESS: NEW FILE[^\]]*\]\s*",
                                    "",
                                    content,
                                    flags=re.IGNORECASE,
                                )
                                diff = "".join(f"+{line}\n" for line in file_body.splitlines())

                            b["approval"] = {
                                "arguments": tool_args.pop(tc_id, {}),
                                "decision": "rejected" if is_rejected else "approved",
                                "diff": diff,
                            }
                        else:
                            tool_args.pop(tc_id, None)
                        matched = True
                        break
                if not matched and t_name:
                    stripped_content = content.strip()
                    is_err = (
                        stripped_content.startswith((
                            "[TOOL ERROR]",
                            "[ERROR]",
                            "[SYSTEM NOTICE] <error>",
                        ))
                        or "[TOOL SKIPPED]" in content
                    )
                    tool_block: dict[str, Any] = {
                        "kind": "tool",
                        "toolCallId": tc_id,
                        "name": t_name,
                        "target": resolve_target(tool_args.get(tc_id, {}), tool_name=t_name),
                        "stdout": content,
                        "status": "error" if is_err else "success",
                    }
                    if t_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                        is_rejected = "[TOOL SKIPPED]" in content
                        diff = None
                        diff_match = re.search(r"```diff\n([\s\S]*?)\n```", content)
                        if diff_match:
                            diff = diff_match.group(1)
                        tool_block["approval"] = {
                            "arguments": tool_args.pop(tc_id, {}),
                            "decision": "rejected" if is_rejected else "approved",
                            "diff": diff,
                        }
                    turn["workGroup"]["blocks"].append(tool_block)

        elif kind == "system_notice":
            level = event.get("level")
            if not level:
                if "[TURN ABORTED]" in content or "FAILED" in content:
                    level = "error"
                elif "warning" in content.lower() or "stagnant" in content.lower() or "budget" in content.lower():
                    level = "warning"
                else:
                    level = "info"
            clean_text = re.sub(r"^<system_notice>\n?", "", content.strip())
            clean_text = re.sub(r"\n?</system_notice>$", "", clean_text)
            turn["workGroup"]["blocks"].append({
                "kind": "notice",
                "text": clean_text,
                "level": level,
            })

    for turn in turns.values():
        if turn.get("response") is None:
            turn["workGroup"]["finalized"] = False

    return list(turns.values())
