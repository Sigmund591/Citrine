# Citrine
# src/agents/tool_target.py
# Purpose: Extract concise human-readable target labels from heterogeneous tool
#          arguments for UI display, telemetry, and skill activation detection.

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from src.tools.tool_parser import unwrap_tool_call

if TYPE_CHECKING:
    from src.agents.interfaces import AgentUIBridge

__all__ = [
    "detect_skill_name",
    "render_special_tool_ui",
    "resolve_target",
]

_LINES_SUFFIX_RE = re.compile(r"\s*\((?:Lines.*?|Entire File)\)$")


def resolve_target(args: Any, tool_name: str = "") -> str:
    """Render a short human-readable target label from already-parsed tool arguments.

    `args` is pre-parsed by the caller (see `_dispatch_tool_calls`) —
    argument JSON is parsed exactly once per dispatch, not re-parsed here.
    """
    try:
        if isinstance(args, dict):
            if tool_name == "call_tool":
                inner_name, inner_args = unwrap_tool_call(tool_name, args)
                return resolve_target(inner_args, tool_name=inner_name)

            target = ""
            if tool_name == "grep" and "pattern" in args:
                pat = str(args.get("pattern", ""))
                pth = str(args.get("path", "."))
                target = f"'{pat}' in {pth}"
            elif "path" in args:
                target = str(args["path"])
                s_line, e_line = args.get("start_line"), args.get("end_line")
                if s_line is not None or e_line is not None:
                    target += f" (Lines {s_line or '?'}→{e_line or '?'})"
                elif tool_name == "read_file" or args.get("action") == "read":
                    target += " (Entire File)"
                elif tool_name == "write_file":
                    try:
                        from src.tools.workspace_context import get_executor

                        p = get_executor()._resolve_path(args["path"])
                        if not p.exists():
                            target += " new !"
                    except Exception:
                        pass
            elif tool_name == "list_past_sessions":
                target = f"limit {args.get('limit', 10)}"
            elif tool_name == "read_past_session":
                if args.get("session_id"):
                    target = f"session {args['session_id']}"
                else:
                    target = f"offset {args.get('offset', 1)}"
            elif tool_name == "search_past_sessions":
                target = f"'{args.get('query', '')}'"
            elif tool_name == "manage_user_profile":
                action = str(args.get("action", ""))
                if action == "add":
                    fact = str(args.get("fact", ""))
                    target = f"'{fact[:60]}...'" if len(fact) > 60 else f"'{fact}'"
                elif action == "replace":
                    old_t = str(args.get("old_text", ""))
                    new_f = str(args.get("new_fact", ""))
                    target = (
                        f"'{old_t}' → '{new_f[:40]}...'"
                        if len(new_f) > 40
                        else f"'{old_t}' → '{new_f}'"
                    )
                else:  # remove
                    target = f"'{args.get('old_text', '')}'"
            elif tool_name == "run_python_snippet":
                code = str(args.get("code", "")).strip()
                first_line = code.split("\n", 1)[0]
                target = f"{first_line[:60]}..." if len(first_line) > 60 else first_line
            else:
                target = str(
                    args.get("command")
                    or args.get("code")
                    or args.get("directory")
                    or args.get("pattern")
                    or args.get("func_name")
                    or args.get("query")
                    or args.get("name")
                    or args.get("fact")
                    or args.get("old_text")
                    or ""
                )

            if "action" in args:
                target = f"{args['action']} {target}".strip()
            return target
    except Exception:
        pass
    return ""


def detect_skill_name(tool_name: str, target_clean: str) -> str | None:
    """Return the skill name a tool call unlocked, or None if it didn't.

    Tools return plain strings (see docs/TOOL_SYSTEM.md), so this infers
    the skill from the call site: load_skill's own argument, or the
    SKILL.md path a read_file call targeted.
    """
    if tool_name == "load_skill":
        return target_clean
    if (
        tool_name == "read_file"
        and "skills/" in target_clean.replace("\\", "/")
        and target_clean.endswith("SKILL.md")
    ):
        parts = target_clean.replace("\\", "/").split("/")
        return parts[-2] if len(parts) >= 2 else "Unknown"
    return None


def render_special_tool_ui(
    ui: AgentUIBridge,
    tool_name: str,
    target: str,
    status: str,
    turn_id: str,
) -> None:
    """Post-tool decoration: skill label updates and directory trees."""
    target_clean = _LINES_SUFFIX_RE.sub("", target)

    if status == "success":
        skill_name = detect_skill_name(tool_name, target_clean)
        if skill_name is not None:
            try:
                ui.set_turn(
                    turn_id, skill_name.replace("-", " ").replace("_", " ").title()
                )
            except Exception:
                pass
