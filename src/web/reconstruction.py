# Citrine
# src/web/reconstruction.py
# Purpose: Reconstructs high-level Web UI turns from raw SessionLog/TurnEvent streams.
#

import re
from typing import Any

from src.agents.response_parser import resolve_final_answer
from src.agents.tool_target import resolve_target
from src.tools.tool_parser import sanitize_json_arguments, unwrap_tool_call

# A streamed agent block that is the final_answer call itself (not prose that
# mentions it). Mirrored by LEAKED_FINAL_ANSWER in the frontend reducer.
_RE_LEAKED_FINAL_ANSWER = re.compile(
    r"^\s*(?:<final_answer\b|```\s*final_answer\b|<tool_call>[\s\S]*?final_answer"
    r"|\{\s*\"(?:name\"\s*:\s*\"final_answer\"|content\"|next_steps\"))",
    re.IGNORECASE,
)


def _is_response_duplicate(block_text: str, response_text: str) -> bool:
    """True when a streamed agent block only repeats or leaks the final response."""
    stripped = block_text.strip()
    return stripped == response_text.strip() or bool(_RE_LEAKED_FINAL_ANSWER.match(stripped))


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
            for tc in sanitize_json_arguments(tool_calls):
                fn = tc.get("function", {})
                name, args = unwrap_tool_call(fn.get("name", ""), tc.get("_parsed_arguments", {}))
                if not isinstance(args, dict):
                    args = {}
                if name == "final_answer":
                    has_final_answer = True
                    final_text, final_steps = resolve_final_answer(args, content)
                    turn["response"] = {
                        "content": final_text,
                        "title": event.get("title", "Agent"),
                        "nextSteps": final_steps,
                        **({"tps": event["tps"]} if event.get("tps") is not None else {}),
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
                    # A recorded call is not evidence of an approval request.
                    # Only the live ToolApprovalGate supplies pending payloads.
                    turn["workGroup"]["blocks"].append(tool_block)

            if content.strip() and not has_final_answer:
                if not tool_calls:
                    if turn["response"] is None:
                        turn["response"] = {
                            "content": content,
                            "title": event.get("title", "Agent"),
                            "nextSteps": [],
                        }
                    elif not turn["response"].get("content"):
                        turn["response"]["content"] = content
                else:
                    turn["workGroup"]["blocks"].append({
                        "kind": "agent",
                        "title": event.get("title", "Agent"),
                        "style": "default",
                        "content": content,
                        "finalized": True,
                    })
            elif content.strip() and has_final_answer and turn["response"] is None:
                ev_tps = event.get("tps") if isinstance(event, dict) else getattr(event, "tps", None)
                turn["response"] = {
                    "content": content,
                    "title": event.get("title", "Agent"),
                    "nextSteps": [],
                    **({"tps": ev_tps} if ev_tps is not None else {}),
                }

        elif kind == "tool":
            tc_id = str(event.get("tool_call_id") or "")
            t_name = event.get("name")
            if t_name != "final_answer":
                matched = False
                ev_tps = event.get("tps") if isinstance(event, dict) else getattr(event, "tps", None)
                ev_elapsed = event.get("elapsed_ms") if isinstance(event, dict) else getattr(event, "elapsed_ms", None)
                for b in turn["workGroup"]["blocks"]:
                    if b.get("kind") == "tool" and b.get("toolCallId") == tc_id:
                        b["stdout"] = content
                        stripped_content = content.strip()
                        is_err = stripped_content.startswith((
                            "[TOOL ERROR]",
                            "[ERROR]",
                            "[SYSTEM NOTICE] <error>",
                            "[TOOL SKIPPED]",
                        ))
                        b["status"] = "error" if is_err else "success"
                        if ev_tps is not None:
                            b["tps"] = ev_tps
                        if ev_elapsed is not None:
                            b["elapsedMs"] = ev_elapsed

                        tool_name = b.get("name") or t_name
                        if tool_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                            is_rejected = stripped_content.startswith("[TOOL SKIPPED]")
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

                            # Execution does not prove approval: file gating can
                            # be disabled. Preserve the diff without inventing a decision.
                            b["approval"] = {
                                "arguments": tool_args.pop(tc_id, {}),
                                "decision": "rejected" if is_rejected else "unknown",
                                **({"diff": diff} if diff is not None else {}),
                            }
                        else:
                            tool_args.pop(tc_id, None)
                        matched = True
                        break
                if not matched and t_name:
                    stripped_content = content.strip()
                    is_err = stripped_content.startswith((
                        "[TOOL ERROR]",
                        "[ERROR]",
                        "[SYSTEM NOTICE] <error>",
                        "[TOOL SKIPPED]",
                    ))
                    tool_block: dict[str, Any] = {
                        "kind": "tool",
                        "toolCallId": tc_id,
                        "name": t_name,
                        "target": resolve_target(tool_args.get(tc_id, {}), tool_name=t_name),
                        "stdout": content,
                        "status": "error" if is_err else "success",
                        **({"tps": ev_tps} if ev_tps is not None else {}),
                        **({"elapsedMs": ev_elapsed} if ev_elapsed is not None else {}),
                    }
                    if t_name in ("write_file", "multi_edit", "run_bash_command", "run_python_snippet"):
                        is_rejected = stripped_content.startswith("[TOOL SKIPPED]")
                        diff = None
                        diff_match = re.search(r"```diff\n([\s\S]*?)\n```", content)
                        if diff_match:
                            diff = diff_match.group(1)
                        tool_block["approval"] = {
                            "arguments": tool_args.pop(tc_id, {}),
                            "decision": "rejected" if is_rejected else "unknown",
                            **({"diff": diff} if diff is not None else {}),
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


class PresentationSnapshot:
    """Session-local, compact projection of UI events, never a persistence log.

    One block per rendered block (not per chunk). Only initialization reads the
    canonical SessionLog. Snapshot capture and projection run synchronously on
    the same event loop as bridge publication.
    """

    def __init__(self) -> None:
        self.turns: list[dict[str, Any]] = []
        self.status = {"state": "Idle", "tps": 0, "ctxPct": 0}
        self.tool_budget = {"used": 0, "total": 15}
        self.skill = "—"

    def _turn(self) -> dict[str, Any]:
        if not self.turns:
            self.turns.append(self.empty_turn(1))
        return self.turns[-1]

    @staticmethod
    def empty_turn(number: int, content: str = "") -> dict[str, Any]:
        return {"turnNumber": number, "userMessage": content,
                "workGroup": {"blocks": [], "finalized": False}, "response": None}

    def apply(self, event: dict[str, Any]) -> None:
        kind = event["type"]
        if kind == "clear_timeline":
            self.turns = []
        elif kind == "turn_rollback":
            # Retain live stdout for surviving turns; reconstructed turns are a
            # fallback only for callers that populated SessionLog directly.
            surviving: dict[int, dict[str, Any]] = {
                t["turnNumber"]: t for t in self.turns if t["turnNumber"] < event["target_turn"]
            }
            turns_input: list[dict[str, Any]] = event.get("turns") or list(surviving.values())
            self.turns = [surviving.get(t["turnNumber"], t) for t in turns_input]
            event["turns"] = self.turns
        elif kind in ("user_message", "turn_start"):
            number = event["turn_number"]
            turn = next((t for t in self.turns if t["turnNumber"] == number), None)
            if turn is None and number:
                turn = self.empty_turn(number)
                self.turns.append(turn)
            if kind == "user_message" and turn is not None:
                turn["userMessage"] = event["content"]
        elif kind == "block_start":
            block = {"kind": "thinking" if event["kind"] == "thinking" else "agent",
                     "title": event["title"], "content": "", "finalized": False}
            if block["kind"] == "agent":
                block["style"] = event["style"]
            self._turn()["workGroup"]["blocks"].append(block)
        elif kind in ("chunk", "block_end"):
            blocks = self.turns[-1]["workGroup"]["blocks"] if self.turns else []
            if blocks and blocks[-1]["kind"] in ("agent", "thinking"):
                block = blocks[-1]
                if kind == "chunk":
                    block["content"] += event["text"]
                elif not block["content"].strip():
                    blocks.pop()
                else:
                    block["finalized"] = True
        elif kind in ("tool_start", "approval_request"):
            blocks = self._turn()["workGroup"]["blocks"]
            matched_tool = next((b for b in blocks if b["kind"] == "tool" and b["toolCallId"] == event["tool_call_id"]), None)
            if matched_tool is None:
                tool: dict[str, Any] = {"kind": "tool", "toolCallId": event["tool_call_id"],
                        "name": event["name"], "target": event["target"], "stdout": "", "status": "running"}
                blocks.append(tool)
            else:
                tool = matched_tool
            tool["name"] = event["name"]
            tool["target"] = event["target"] or tool["target"]
            if kind == "approval_request":
                approval: dict[str, Any] = {"arguments": event["arguments"], "decision": "pending"}
                if "diff" in event:
                    approval["diff"] = event["diff"]
                tool["approval"] = approval
        elif kind in ("tool_stdout", "tool_end", "approval_resolved"):
            blocks = self.turns[-1]["workGroup"]["blocks"] if self.turns else []
            tools = [b for b in blocks if b["kind"] == "tool"]
            matches = [b for b in tools if event.get("tool_call_id") and b["toolCallId"] == event["tool_call_id"]]
            if not matches and kind == "tool_end":
                matches = [b for b in reversed(tools) if b["name"] == event["name"] and b["status"] == "running"][:1]
            for tool in matches:
                if kind == "tool_stdout":
                    tool["stdout"] += event["text"]
                elif kind == "tool_end":
                    tool["status"] = "success" if event["status"] == "success" else "error"
                    if "tps" in event and event["tps"] is not None:
                        tool["tps"] = event["tps"]
                    if "elapsed_ms" in event and event["elapsed_ms"] is not None:
                        tool["elapsedMs"] = event["elapsed_ms"]
                elif tool.get("approval"):
                    tool["approval"]["decision"] = event["decision"]
        elif kind == "turn_response" and self.turns:
            turn = self.turns[-1]
            turn["workGroup"]["blocks"] = [b for b in turn["workGroup"]["blocks"] if
                b["kind"] != "agent" or not _is_response_duplicate(b["content"], event["content"])]
            turn["workGroup"]["finalized"] = True
            turn["response"] = {
                "content": event["content"],
                "title": event["title"],
                "nextSteps": event.get("next_steps", []),
                **({"tps": event["tps"]} if "tps" in event and event["tps"] is not None else {}),
                **({"telemetry": event["telemetry"]} if "telemetry" in event and event["telemetry"] is not None else {}),
            }
        elif kind in ("work_group_end", "turn_complete"):
            if kind == "turn_complete":
                self.status["state"] = "Idle"
            if self.turns:
                turn = self.turns[-1]
                turn["workGroup"]["finalized"] = True
                if kind == "turn_complete":
                    for block in turn["workGroup"]["blocks"]:
                        if block["kind"] in ("thinking", "agent"):
                            block["finalized"] = True
                        elif block["kind"] == "tool":
                            if block["status"] == "running":
                                block["status"] = "error"
                            if block.get("approval", {}).get("decision") == "pending":
                                block["approval"]["decision"] = "rejected"
        elif kind in ("notice", "error"):
            self._turn()["workGroup"]["blocks"].append({"kind": "notice", "text": event["text"], "level": event.get("level", "error")})
        elif kind == "status":
            for source, target in (("state", "state"), ("tps", "tps"), ("ctx_pct", "ctxPct")):
                if source in event:
                    self.status[target] = event[source]
        elif kind == "telemetry" and isinstance(event["telemetry"].get("tps"), (float, int)):
            self.status["tps"] = event["telemetry"]["tps"]
        elif kind == "tool_budget":
            self.tool_budget = {"used": event["used"], "total": event["total"]}
        elif kind == "set_turn" and event.get("skill"):
            self.skill = event["skill"]
