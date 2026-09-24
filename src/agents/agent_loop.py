# Citrine v0.3.0
# src/agents/agent_loop.py
# Purpose: Bounded ReAct execution loop — iterates LLM ↔ tool dispatch until
#          the model calls `final_answer` or the budget is exhausted.
#

import ast
import asyncio
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from src.agents.interfaces import AgentUIBridge
from src.agents.session_log import SessionLog
from src.agents.stagnation import StagnationDetector
from src.agents.streaming import StreamHandler
from src.agents.turn_bootstrap import bootstrap_turn
from src.core import config
from src.core.schemas import KernelRequest
from src.core.telemetry import TelemetryEmitter
from src.kernel.kernel_adapter import KernelAdapter
from src.kernel.tool_parser import extract_xml_tools, sanitize_json_arguments
from src.memory.memory_scribe import MemoryScribe
from src.tools.tool_executor import registry
from src.tools.workspace_context import session_scope
from src.utils import llm_utils

logger = logging.getLogger("citrine.agent_loop")


_RE_BRACKETS_ANY = re.compile(r"\[.*?\]", re.DOTALL)
_RE_BRACKETS_CAPTURE = re.compile(r"\[(.*?)\]", re.DOTALL)
_RE_QUOTED_STRINGS = re.compile(r"['\"]([^'\"]+)['\"]")

_RE_FENCED_FINAL_ANSWER = re.compile(
    r"```(?:final_answer|tool_code|tool_call|tool|json)?\s*(\{.*?\})\s*(?:```|$)",
    re.DOTALL | re.IGNORECASE,
)
_RE_NEXT_STEPS_XML = re.compile(
    r"(?:<tool_call>)?\s*<function=next_steps>\s*(?:<parameter=next_steps>)?(.*?)(?:</parameter>)?\s*(?:</function>)?\s*(?:</tool_call>)?",
    re.DOTALL | re.IGNORECASE,
)
_RE_TOOL_CALL_BLOCK = re.compile(r"<tool_call>.*?(?:</tool_call>|$)", re.DOTALL | re.IGNORECASE)
_RE_LEAKED_TOOL_TAGS = re.compile(
    r"</?(?:tool_call|function(?:=[^>]+)?|parameter(?:=[^>]+)?)>",
    re.IGNORECASE,
)
_RE_PY_NEXT_STEPS = re.compile(r"next_steps\s*=\s*(\[.*?\])", re.DOTALL | re.IGNORECASE)
_RE_BARE_JSON_END = re.compile(
    r"(\{\s*\"(?:content|next_steps|name)\".*?\})\s*$", re.DOTALL | re.IGNORECASE
)
_RE_STRIP_HEADER_MARKDOWN = re.compile(r"[*#_:`]")
_RE_LIST_ITEM_PREFIX = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.+)$")
_RE_STRIP_ITEM_MARKDOWN = re.compile(r"[*_`]")
_RE_CLOSING_CHOICE_QUESTION = re.compile(
    r"(?:(?:do you want to|would you like to|want to|shall we|should we)\s+)(.+?)\s*,\s*or\s+(.+?)\??$",
    re.IGNORECASE,
)


def _parse_list_payload(payload: str) -> list[str]:
    """Safely parse next_steps strings from JSON, Python literal, or bracketed string formats."""
    payload = payload.strip()
    if not payload:
        return []

    # 1. Try JSON / dict
    try:
        data = json.loads(payload)
        if isinstance(data, dict):
            ns = data.get("next_steps") or data.get("steps") or []
            if isinstance(ns, list):
                return [str(x).strip() for x in ns if str(x).strip()][:3]
        elif isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()][:3]
    except Exception:
        pass

    # 2. Try ast.literal_eval for Python list syntax e.g. ["Step 1", "Step 2"]
    try:
        match_bracket = _RE_BRACKETS_ANY.search(payload)
        if match_bracket:
            val = ast.literal_eval(match_bracket.group(0))
            if isinstance(val, list):
                return [str(x).strip() for x in val if str(x).strip()][:3]
    except Exception:
        pass

    # 3. Fallback regex search for quoted strings inside brackets
    match_bracket = _RE_BRACKETS_CAPTURE.search(payload)
    if match_bracket:
        inner = match_bracket.group(1)
        items = _RE_QUOTED_STRINGS.findall(inner)
        if items:
            return [item.strip() for item in items if item.strip()][:3]

    return []


def extract_suggested_next_steps_and_clean(text: str) -> tuple[str, list[str]]:
    """Extract actionable next steps and sanitize leaked tool/parameter syntax from raw text.

    Handles:
    - Tool/XML call syntax (<tool_call>, <function=next_steps>, etc.)
    - Python assignments (next_steps = [...])
    - Bare JSON blocks ({"next_steps": [...]})
    - Markdown headers (### Next Steps)
    - Closing questions (Would you like to X, or Y?)
    """
    if not text:
        return "", []

    cleaned = text
    extracted: list[str] = []

    # 0. Fenced final_answer / tool_call / json block (closed or unclosed)
    m_fence = _RE_FENCED_FINAL_ANSWER.search(cleaned)
    if m_fence:
        payload = m_fence.group(1).strip()
        try:
            data = json.loads(payload)
            if isinstance(data, dict):
                ns = data.get("next_steps") or data.get("steps") or []
                if isinstance(ns, list) and not extracted:
                    extracted = [str(x).strip() for x in ns if str(x).strip()][:3]
                text_before = cleaned[:m_fence.start()].strip()
                if not text_before and data.get("content"):
                    cleaned = str(data["content"]).strip()
                else:
                    cleaned = text_before
        except Exception:
            items = _parse_list_payload(payload)
            if items and not extracted:
                extracted = items
            cleaned = cleaned[:m_fence.start()].strip()

    # 1. Pseudo-tool call or Hermes XML targeting next_steps
    m_xml = _RE_NEXT_STEPS_XML.search(cleaned)
    if m_xml:
        payload = m_xml.group(1).strip()
        items = _parse_list_payload(payload)
        if items:
            extracted.extend(items)
        cleaned = cleaned[:m_xml.start()] + cleaned[m_xml.end():]

    # 2. Generic unclosed or closed <tool_call> block containing next_steps or final_answer
    tool_call_match = _RE_TOOL_CALL_BLOCK.search(cleaned)
    if tool_call_match:
        payload = tool_call_match.group(0)
        items = _parse_list_payload(payload)
        if items and not extracted:
            extracted.extend(items)
        cleaned = cleaned[:tool_call_match.start()] + cleaned[tool_call_match.end():]

    # 3. Strip any stray closing/opening tags from leaked tool wrappers
    cleaned = _RE_LEAKED_TOOL_TAGS.sub("", cleaned)

    # 4. Python-style assignment: next_steps = [...]
    m_py = _RE_PY_NEXT_STEPS.search(cleaned)
    if m_py:
        if not extracted:
            items = _parse_list_payload(m_py.group(1))
            if items:
                extracted.extend(items)
        cleaned = cleaned[:m_py.start()] + cleaned[m_py.end():]

    # 5. Bare JSON dictionary at the end: {"next_steps": [...]} or {"content": ..., "next_steps": [...]}
    bare_json_match = _RE_BARE_JSON_END.search(cleaned)
    if bare_json_match:
        payload = bare_json_match.group(1).strip()
        try:
            data = json.loads(payload)
            if isinstance(data, dict):
                ns = data.get("next_steps") or data.get("steps") or []
                if isinstance(ns, list) and not extracted:
                    extracted = [str(x).strip() for x in ns if str(x).strip()][:3]
                text_before = cleaned[:bare_json_match.start()].strip()
                if not text_before and data.get("content"):
                    cleaned = str(data["content"]).strip()
                else:
                    cleaned = text_before
        except Exception:
            pass

    cleaned = cleaned.rstrip()

    # 6. Look for explicit lists following a next-steps/options/follow-up header
    if not extracted:
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        header_idx = -1
        for i, line in enumerate(lines):
            clean_l = _RE_STRIP_HEADER_MARKDOWN.sub("", line).strip().lower()
            if clean_l in (
                "next steps", "suggested next steps", "potential next steps",
                "follow-ups", "options", "what next", "suggestions", "next actions"
            ) or clean_l.startswith("next step"):
                header_idx = i
                break

        if header_idx != -1 and header_idx < len(lines) - 1:
            for line in lines[header_idx + 1:]:
                m = _RE_LIST_ITEM_PREFIX.match(line)
                if m:
                    item = _RE_STRIP_ITEM_MARKDOWN.sub("", m.group(1)).strip()
                    if item:
                        extracted.append(item[:80])
                elif extracted:
                    break

    # 7. Closing question offering choices ("Want to X, or Y?")
    if not extracted:
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        if lines:
            last_line = lines[-1]
            question_match = _RE_CLOSING_CHOICE_QUESTION.search(last_line)
            if question_match:
                opt1 = question_match.group(1).strip()
                opt2 = question_match.group(2).rstrip("?").strip()
                opt1 = _RE_STRIP_ITEM_MARKDOWN.sub("", opt1)
                opt2 = _RE_STRIP_ITEM_MARKDOWN.sub("", opt2)
                if opt1 and opt2 and len(opt1) < 60 and len(opt2) < 60:
                    extracted = [opt1[:1].upper() + opt1[1:], opt2[:1].upper() + opt2[1:]]

    return cleaned.strip(), extracted[:3]


def extract_suggested_next_steps(text: str) -> list[str]:
    """Extract actionable next steps or suggestions from raw model text.

    Used when models breach the terminal contract by emitting conversational
    text without explicitly calling the final_answer tool.
    """
    _, steps = extract_suggested_next_steps_and_clean(text)
    return steps


_LINES_SUFFIX_RE = re.compile(r"\s*\((?:Lines.*?|Entire File)\)$")

@dataclass
class TurnBudget:
    """State machine for turn budget tracking.

    Encapsulates soft limit, hard limit (2× soft), max iterations,
    stranded count, and tools_used into one object with explicit
    properties instead of ad-hoc comparisons scattered across run_loop.
    """
    soft_limit: int = 15
    hard_limit: int = 30
    max_iterations: int = 20
    tools_used: int = 0
    stranded_count: int = 0

    # --- Boolean properties ---

    @property
    def soft_exhausted(self) -> bool:
        return self.tools_used >= self.soft_limit

    @property
    def hard_exhausted(self) -> bool:
        return self.tools_used >= self.hard_limit

    def is_exhausted(self, iteration: int) -> bool:
        """True when the loop should strip tools from the next request."""
        return iteration >= self.max_iterations - 1 or self.hard_exhausted

    # --- Mutation methods ---

    def use_tool(self) -> int:
        """Increment and return new tools_used count."""
        self.tools_used += 1
        return self.tools_used

    def force_exhaust(self) -> None:
        """Set tools_used to the hard limit to prevent further dispatch."""
        self.tools_used = self.hard_limit

    def record_strand_and_check_terminal(self) -> bool:
        """Increment stranded count and return True if terminally stuck (> 3)."""
        self.stranded_count += 1
        return self.stranded_count > 3

    def strand(self) -> bool:
        """Increment stranded count. Backward-compatible alias for record_strand_and_check_terminal()."""
        return self.record_strand_and_check_terminal()


class ReActAgent:
    def __init__(
        self,
        kernel: KernelAdapter,
        ui: AgentUIBridge,
        scribe: MemoryScribe,
        tool_registry: Any = None,
        output_folder: str = "output",
        enable_tts: Optional[bool] = None,
    ):
        self.kernel = kernel
        self.ui = ui
        self.scribe = scribe
        self.output_folder = output_folder
        self.enable_tts = enable_tts if enable_tts is not None else bool(config.get("tts.auto_speak", False))

        if tool_registry is None:
            tool_registry = registry
        self.tool_registry = tool_registry

        self.citrine_model = self.kernel.config["citrine_model"]
        self.context_window = self.kernel.config.get("context_window", 8192)
        self.max_output_tokens = self.kernel.config.get("max_output_tokens", 8192)
        self.enable_model_thinking = self.kernel.config.get(
            "enable_model_thinking", False
        )

        self.turn_tool_budget = config.get("agent.turn_tool_budget", 15)
        self.turn_hard_tool_budget = config.get("agent.turn_hard_tool_budget", self.turn_tool_budget * 2)
        self.turn_max_iterations = config.get("agent.turn_max_iterations", 20)
        self.chat_temperature = self.kernel.config.get("chat_temperature", 0.5)

        self.repeat_intercept_threshold = int(
            config.get("memory.repeat_intercept_threshold", 2)
        )

        # Agent loop tunables from config.yaml -> agent:
        self.max_thinking_chars = int(config.get("agent.max_thinking_chars", 8000))
        self.max_tool_result_chars_base = int(config.get("agent.max_tool_result_chars", 12000))
        self.payload_token_threshold = int(config.get("agent.payload_token_threshold", 2000))

        self.stream_handler = StreamHandler(
            kernel=self.kernel,
            ui=self.ui,
            citrine_model=self.citrine_model,
            context_window=self.context_window,
            on_tts_speak=(lambda text: self._speak(text)) if self.enable_tts else None,
            stream_flush_ms=int(config.get("agent.stream_flush_ms", 150)),
            stream_telemetry_interval=int(config.get("agent.stream_telemetry_interval", 10)),
        )

    async def execute_turn(
        self,
        session_log: 'SessionLog',
        prompt_builder: Any,
        turn_count: int,
        workspace_root: Path,
        install_dir: Path,
        active_mode: str = "agent",
    ) -> None:
        sid = getattr(self.scribe, "session_id", None) if self.scribe else None
        with session_scope(sid, self.scribe):
            last = session_log.events[-1] if session_log.events else None
            user_goal = last.content if last else "Chat"

            setup = await bootstrap_turn(
                self.scribe,
                self.tool_registry,
                session_log,
                prompt_builder,
                user_goal,
                workspace_root=workspace_root,
                install_dir=install_dir,
                session_id=sid,
                active_mode=active_mode,
                ui=self.ui,
            )

            self.output_folder = str(setup.turn_dir / "Artifacts")

            telemetry = TelemetryEmitter(setup.turn_id, str(setup.turn_dir))
            telemetry.emit("TURN_START", user_goal=user_goal, mode="execution")
            await self.scribe.log_raw_request(user_goal, turn_count)

            self.ui.set_turn(setup.turn_id, "")

            try:
                await self.run_loop(
                    setup.turn_id,
                    setup.turn_dir,
                    user_goal,
                    telemetry,
                    session_log,
                    setup.system_content,
                    active_mode=active_mode,
                )
            finally:
                # Finalize turn (single write at turn end instead of per-tool-call)
                await self.scribe.write_turn(setup.turn_dir, setup.turn_id, user_goal, session_log)
                if hasattr(self.scribe, "rebuild_index"):
                    try:
                        await asyncio.to_thread(self.scribe.rebuild_index)
                    except Exception as e:
                        logger.debug("Turn-end memory index rebuild failed: %s", e)
                telemetry.emit("TURN_END")



    def _handle_stuck_agent(
        self,
        clean_text: str,
        thinking: str,
        budget_failure: bool,
        thought_failure: bool,
        budget: TurnBudget,
    ) -> tuple[dict, list[dict]]:
        MAX_THINKING_CHARS = self.max_thinking_chars

        # Determine if this was purely a thinking block
        is_pure_thought = not clean_text.strip()
        base_text = clean_text if not is_pure_thought else thinking

        if not base_text.strip():
            assistant_msg = {"role": "assistant", "content": "[No response content generated]"}
            user_msgs = [
                {
                    "role": "notice",
                    "content": (
                        "Your last turn produced NO response output or was truncated by context limits before completing. "
                        "If you have the information needed, call `final_answer` now to deliver your response. "
                        "If you still need information, call an appropriate tool with concise arguments."
                    ),
                }
            ]
            return assistant_msg, user_msgs

        # Preserve the beginning and end of the thought to maintain context
        excerpt = llm_utils.truncate_output(base_text, max_chars=MAX_THINKING_CHARS)

        if is_pure_thought:
            excerpt = f"[Internal Thought Process — the user has NOT seen this]\n{excerpt}"

        # Send the excerpt back as plain text to avoid early stop token issues with <think>
        assistant_msg = {"role": "assistant", "content": excerpt}

        # Nudges are recorded as kind="notice" events — the request projection
        # wraps them in <system_notice> and renders them as user role.
        user_msgs = []

        if budget_failure:
            user_msgs.append(
                {
                    "role": "notice",
                    "content": (
                        "FAILED TO PROGRESS: ABSOLUTE TOOL BUDGET EXCEEDED. "
                        "Tools are now unavailable. Think carefully to finalize your reasoning, "
                        "and deliver your final response to the user NOW as plain text."
                    ),
                }
            )
            budget.force_exhaust()
        elif thought_failure:
            user_msgs.append(
                {
                    "role": "notice",
                    "content": (
                        "Your last turn produced ONLY an internal thought process. The user "
                        "has seen none of it. If that thought already contains the answer "
                        "you composed, extract and deliver that exact answer to the user now "
                        "exclusively via the `final_answer` tool. Respond exclusively to the "
                        "user's CURRENT request. If you still need information, call an appropriate "
                        "tool to proceed."
                    ),
                }
            )

        return assistant_msg, user_msgs

    _CHAT_MODE_TOOLS: frozenset[str] = frozenset({"final_answer", "web_search"})
    _BUDGET_EXEMPT_TOOLS: frozenset[str] = frozenset({"update_working_memory", "plan"})
    _GATED_TOOLS: frozenset[str] = frozenset({"run_bash_command", "run_python_snippet"})
    _FILE_EDIT_TOOLS: frozenset[str] = frozenset({"multi_edit", "write_file"})

    def _is_gated_tool(self, tool_name: str) -> bool:
        """Check if a tool requires user approval before execution."""
        if tool_name in self._GATED_TOOLS:
            return True
        if tool_name in self._FILE_EDIT_TOOLS:
            return bool(config.get("agent.gate_file_edits", True))
        if bool(config.get("agent.gate_mcp_tools", True)):
            is_mcp = getattr(self.tool_registry, "is_mcp_tool", None)
            if callable(is_mcp) and is_mcp(tool_name) is True:
                return True
        return False

    def _get_working_memory_path(self) -> Optional[Path]:
        """Resolve the path to the active session's working_memory.md if available."""
        if not self.scribe:
            return None
        session_dir = getattr(self.scribe, "session_dir", None)
        if isinstance(session_dir, (str, Path)):
            return Path(session_dir) / "working_memory.md"
        workspace_root = getattr(self.scribe, "workspace_root", None)
        session_id = getattr(self.scribe, "session_id", None)
        if isinstance(workspace_root, (str, Path)) and isinstance(session_id, str):
            return Path(workspace_root) / ".citrine" / "sessions" / session_id / "working_memory.md"
        return None

    def _get_chat_mode_tools(self) -> list[dict] | None:
        """Return the restricted tool schema for chat mode: only final_answer + web_search."""
        all_tools = self.tool_registry.get_litellm_tools()
        filtered = [
            t for t in all_tools
            if t.get("function", {}).get("name") in self._CHAT_MODE_TOOLS
        ]
        return filtered if filtered else None


    async def run_loop(
        self,
        turn_id: str,
        turn_dir: Path,
        user_goal: str,
        telemetry: TelemetryEmitter,
        session_log: 'SessionLog',
        system_content: str,
        active_mode: str = "agent",
    ) -> None:
        """ReAct-style tool-aware chat agent loop."""
        telemetry.emit("AGENT_LOOP_START")

        budget = TurnBudget(
            soft_limit=self.turn_tool_budget,
            hard_limit=self.turn_hard_tool_budget,
            max_iterations=self.turn_max_iterations,
        )

        stagnation = StagnationDetector(threshold=self.repeat_intercept_threshold)

        self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
        self.ui.prepare_turn(turn_number=0)

        try:
            for iteration in range(budget.max_iterations):
                # Per-iteration working memory injection
                iter_system_content = system_content
                wm_path = self._get_working_memory_path()
                if wm_path and wm_path.exists():
                    try:
                        wm_text = wm_path.read_text(encoding="utf-8").strip()
                        if wm_text:
                            iter_system_content = f"{system_content}\n\n<working_memory>\n{wm_text}\n</working_memory>\n"
                    except Exception as e:
                        logger.debug("Failed reading working memory: %s", e)

                request_messages = session_log.to_request(
                    iter_system_content,
                    self.context_window,
                    self.max_output_tokens,
                    payload_token_threshold=self.payload_token_threshold,
                    session_id=self.scribe.session_id if isinstance(getattr(self.scribe, "session_id", None), str) else None,
                )

                loop_messages, budget_exhausted = self._prepare_iteration_messages(
                    request_messages, iteration, budget
                )

                request = KernelRequest(
                    messages=loop_messages,
                    model=self.citrine_model,
                    max_output_tokens=self.max_output_tokens,
                    context_window=self.context_window,
                    temperature=self.chat_temperature,
                    # Structural backstop: when finalization is forced (tools
                    # stripped) or the agent just stranded a pure-thought turn,
                    # disable the think channel so the answer CANNOT be buried
                    # in a <think> block.
                    enable_thinking=(
                        self.enable_model_thinking
                        and not budget_exhausted
                        and budget.stranded_count == 0
                    ),
                    tools=(
                        self._get_chat_mode_tools() if active_mode == "chat"
                        else (self.tool_registry.get_litellm_tools() if not budget_exhausted else None)
                    )
                )

                if not budget_exhausted:
                    self.ui.update_status(state="Thinking")
                else:
                    self.ui.update_status(state="Finalizing")

                est_tok = sum(llm_utils.estimate_tokens(str(m.get("content", ""))) for m in loop_messages)
                logger.info(
                    "Turn %s [Iter %d/%d]: %d messages (~%d est tokens), thinking=%s, tools=%d",
                    turn_id[:8],
                    iteration + 1,
                    budget.max_iterations,
                    len(loop_messages),
                    est_tok,
                    "ON" if request.enable_thinking else "OFF",
                    len(request.tools) if request.tools else 0,
                )

                (
                    raw_text,
                    response_telemetry,
                    tool_calls,
                    thinking,
                    clean_text,
                ) = await self.stream_handler.stream_response(request)

                finish_reason = response_telemetry.get("finish_reason") if response_telemetry else None
                logger.info(
                    "Turn %s [Iter %d]: Stream completed in %.2fs (finish_reason=%s, tools=%d, text_len=%d, thought_len=%d)",
                    turn_id[:8],
                    iteration + 1,
                    response_telemetry.get("duration", 0) if response_telemetry else 0.0,
                    finish_reason,
                    len(tool_calls) if tool_calls else 0,
                    len(clean_text),
                    len(thinking),
                )
                if finish_reason == "length":
                    logger.warning(
                        "Turn %s [Iter %d]: Model generation truncated by context limit or max_output_tokens!",
                        turn_id[:8],
                        iteration + 1,
                    )

                tool_calls, clean_text, thinking = extract_xml_tools(
                    clean_text, thinking, tool_calls
                )

                if not tool_calls:
                    self.ui.update_status(state="Idle")

                self.ui.print_simple_telemetry(response_telemetry)

                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                current_turn = session_log.events[-1].turn if session_log.events else 0

                await self.scribe.log_raw_response(raw_text, current_turn, tool_calls)

                if tool_calls and not budget.hard_exhausted:
                    self.ui.update_status(state="Executing")

                    is_final_answer, budget_blown, any_errors = await self._dispatch_tool_calls(
                        session_log, tool_calls, clean_text,
                        budget, stagnation, iteration,
                        timestamp, current_turn, turn_id, telemetry,
                        thinking=thinking,
                    )

                    if is_final_answer or budget_blown:
                        break

                    if any_errors:
                        err_content = (
                            "TOOL EXECUTION FAILED. "
                            "One or more tools returned an error. Think carefully about WHY it failed. "
                            "If it was a simple typo or syntax error, correct your arguments and try again. "
                            "If the tool is the wrong approach entirely, attempt a different strategy."
                        )
                        session_log.append("notice", err_content, timestamp, current_turn)
                    continue

                failed_to_progress = False
                budget_failure = False
                thought_failure = False

                if budget.hard_exhausted and not clean_text.strip():
                    self.ui.warn("Absolute tool budget exceeded, and model failed to output a final text response.")
                    failed_to_progress = True
                    budget_failure = True
                elif not tool_calls and not clean_text.strip():
                    self.ui.warn("Agent failed to output any tool calls or text response.")
                    failed_to_progress = True
                    thought_failure = True

                if failed_to_progress:
                    if budget.record_strand_and_check_terminal():
                        logger.error(
                            "Turn %s [Iter %d]: Agent terminally stuck "
                            "(stranded_count=%d, budget_failure=%s, thought_failure=%s, finish_reason=%s). Breaking loop.",
                            turn_id[:8],
                            iteration + 1,
                            budget.stranded_count,
                            budget_failure,
                            thought_failure,
                            finish_reason,
                        )
                        telemetry.emit(
                            "AGENT_TERMINALLY_STUCK",
                            turn_id=turn_id,
                            stranded_count=budget.stranded_count,
                            finish_reason=finish_reason,
                        )
                        self.ui.end_work_group()
                        abort_reason = (
                            "Context window exhausted. The model's generation was truncated before completing its response."
                            if finish_reason == "length"
                            else "Agent terminally stuck: Unable to produce an actionable tool call or response after repeated recovery attempts."
                        )
                        self.ui.error(f"[Turn Aborted] {abort_reason}")
                        session_log.append("notice", f"[TURN ABORTED] {abort_reason}", timestamp, current_turn)
                        break

                    ast_msg, usr_msgs = self._handle_stuck_agent(
                        clean_text, thinking, budget_failure, thought_failure, budget
                    )
                    session_log.append(ast_msg["role"], ast_msg.get("content", ""), timestamp, current_turn)
                    for um in usr_msgs:
                        session_log.append(um["role"], um.get("content", ""), timestamp, current_turn)
                    continue

                if clean_text.strip():
                    synthetic_call_id = f"call_synth_{uuid.uuid4().hex[:8]}"
                    clean_text, extracted_next_steps = self._extract_suggested_next_steps_and_clean(clean_text)

                    # 1. Append assistant turn carrying synthetic tool call to satisfy protocol invariants
                    session_log.append(
                        "assistant",
                        "",
                        timestamp,
                        current_turn,
                        tool_calls=[{
                            "id": synthetic_call_id,
                            "type": "function",
                            "function": {
                                "name": "final_answer",
                                "arguments": json.dumps({
                                    "content": clean_text,
                                    "next_steps": extracted_next_steps,
                                }),
                            },
                        }],
                        thinking=thinking or None,
                    )
                    # 2. Handle through standard final_answer delivery path (closes tool call,
                    # presents to UI with interactive next_steps buttons, invokes TTS)
                    self._handle_final_answer(
                        {"content": clean_text, "next_steps": extracted_next_steps},
                        session_log,
                        timestamp,
                        current_turn,
                        tool_call_id=synthetic_call_id,
                    )
                    if telemetry:
                        telemetry.emit("FINAL_ANSWER_SYNTHESIZED", turn=current_turn)
                else:
                    session_log.append("assistant", clean_text, timestamp, current_turn, thinking=thinking or None)
                break

        except Exception as e:
            # Crash recovery: ensure work group closes even on unhandled exceptions.
            # Uses the backward-compatible public alias on the bridge.
            self.ui.end_work_group()
            self.ui.error(f"Chat Error: {e}")
            telemetry.emit("AGENT_LOOP_ERROR", error=str(e))
            return

    def _prepare_iteration_messages(
        self, request_messages: list[dict[str, Any]], iteration: int, budget: TurnBudget
    ) -> tuple[list[dict[str, Any]], bool]:
        # NOTE: no trimming here — session_log.to_request already ran the single
        # manage_context_budget pass with the system message counted. The
        # notices appended below are ephemeral and small.
        loop_messages = list(request_messages)
        budget_exhausted = budget.is_exhausted(iteration)

        if budget_exhausted:
            loop_messages.append(
                {
                    "role": "user",
                    "content": (
                        "<system_notice>\nABSOLUTE TOOL BUDGET OR MAX ITERATIONS REACHED. You may NOT call any more tools except final_answer. "
                        "Conclude your turn NOW by calling final_answer using ONLY the information you have already gathered.\n</system_notice>"
                    ),
                }
            )
        elif budget.soft_exhausted:
            already_warned = any("begin converging" in m.get("content", "") for m in loop_messages)
            if not already_warned:
                loop_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"<system_notice>\nYou have used {budget.tools_used} of ~{budget.soft_limit} expected tools; "
                            "begin converging. Conclude your turn by calling the final_answer tool.\n</system_notice>"
                        ),
                    }
                )
        return loop_messages, budget_exhausted

    async def _dispatch_tool_calls(
        self,
        session_log: 'SessionLog',
        tool_calls: list[dict],
        clean_text: str,
        budget: TurnBudget,
        stagnation: StagnationDetector,
        iteration: int,
        timestamp: str,
        current_turn: int,
        turn_id: str,
        telemetry: Optional[TelemetryEmitter] = None,
        thinking: str = "",
    ) -> tuple[bool, bool, bool]:
        """Dispatch a list of tool calls, updating budget, stagnation, and session log.

        Returns:
            tuple[bool, bool, bool]: (is_final_answer, budget_blown, any_errors)
        """
        tool_calls = sanitize_json_arguments(tool_calls)

        # Persist a wire-clean copy: _parsed_arguments is an internal marker
        # (see sanitize_json_arguments) that must never leave this process —
        # these tool_calls get replayed verbatim as assistant tool_calls on
        # the next turn's request, and the OpenAI-style tool-calling schema
        # litellm normalizes every provider to doesn't tolerate unknown keys.
        persisted_tool_calls = [
            {k: v for k, v in tc.items() if not k.startswith("_")} if isinstance(tc, dict) else tc
            for tc in tool_calls
        ]
        session_log.append(
            "assistant",
            clean_text,
            timestamp,
            current_turn,
            tool_calls=persisted_tool_calls,
            thinking=thinking or None,
        )

        any_errors = False
        is_final_answer = False
        budget_blown = False
        executed_call_ids: set[str | None] = set()

        try:
            for idx, tc in enumerate(tool_calls):
                tc_id = tc.get("id") if isinstance(tc, dict) else None
                tool_name = tc.get("function", {}).get("name", "unknown") if isinstance(tc, dict) else "unknown"
                # sanitize_json_arguments() above is the single deserialization
                # point — every tc here already carries its arguments pre-parsed.
                args = tc.get("_parsed_arguments", {}) if isinstance(tc, dict) else {}
                if not isinstance(args, dict):
                    args = {}

                if tc.get("_citrine_error"):
                    tool_result = tc["_citrine_error"]
                    if tool_name not in self._BUDGET_EXEMPT_TOOLS and tool_name != "final_answer":
                        budget.use_tool()
                    self._render_tool_error(tc.get("id", ""), tool_name, "JSON Parse", tool_result, budget)
                    any_errors = True
                    self._append_tool_error(session_log, tc, tool_name, tool_result, timestamp, current_turn)
                    executed_call_ids.add(tc_id)
                    continue

                if tc.get("type") == "error":
                    tool_result = f"[TOOL ERROR] {tc.get('error')}"
                    if tool_name not in self._BUDGET_EXEMPT_TOOLS and tool_name != "final_answer":
                        budget.use_tool()
                    self._render_tool_error(tc.get("id", ""), tool_name, "Syntax", tool_result, budget)
                    any_errors = True
                    self._append_tool_error(session_log, tc, tool_name, tool_result, timestamp, current_turn)
                    executed_call_ids.add(tc_id)
                    continue

                # final_answer is the terminal contract deliverable — always honor it immediately,
                # even if preceding tool calls in the same batch exhausted the budget.
                if tool_name == "final_answer":
                    self._handle_final_answer(
                        args,
                        session_log,
                        timestamp,
                        current_turn,
                        tc.get("id"),
                        fallback_text=clean_text,
                        skipped_tool_calls=tool_calls[idx + 1:],
                        telemetry=telemetry,
                        executed_call_ids=executed_call_ids,
                    )
                    is_final_answer = True
                    break

                if budget.is_exhausted(iteration):
                    err_msg = "[TOOL ERROR] Absolute tool budget exceeded. Call aborted."

                    session_log.append("tool", err_msg, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"))
                    executed_call_ids.add(tc_id)
                    any_errors = True
                    budget_blown = True
                    continue


                result_compact, unlocked_now, is_error, target, elapsed_ms = await self._execute_single_tool_call(
                    tc, tool_name, args, budget, stagnation, telemetry, turn_id
                )

                if is_error:
                    any_errors = True

                session_log.append("tool", result_compact, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"),
                    unlocked_tools=unlocked_now or None,
                    elapsed_ms=elapsed_ms,
                )
                executed_call_ids.add(tc_id)
        finally:
            # Wire protocol invariant safeguard:
            # If dispatch was interrupted (exception, cancellation, error in single tool execution),
            # guarantee that every tool_call in this batch receives a matching role: "tool" response.
            for tc in tool_calls:
                tc_id = tc.get("id") if isinstance(tc, dict) else None
                if tc_id not in executed_call_ids:
                    t_name = tc.get("function", {}).get("name", "unknown") if isinstance(tc, dict) else "unknown"
                    session_log.append(
                        "tool",
                        "[TOOL ERROR] Execution aborted before completion.",
                        timestamp,
                        current_turn,
                        name=t_name,
                        tool_call_id=tc_id,
                    )
                    executed_call_ids.add(tc_id)

        if not is_final_answer and not budget_blown:
            # Intercept must fire regardless of whether the sig window is full yet —
            # a loop that starts on iteration 2 deserves the same warning as one on
            # iteration 6.
            warning = stagnation.check_iteration()
            if warning:
                self.ui.warn("Stagnant multi-tool loop detected.")
                session_log.append("notice", warning, timestamp, current_turn)

        return is_final_answer, budget_blown, any_errors

    async def _execute_single_tool_call(
        self, tc: dict, tool_name: str, args: dict, budget: TurnBudget,
        stagnation: StagnationDetector, telemetry: TelemetryEmitter | None, turn_id: str,
    ) -> tuple[str, list[str], bool, str, int]:
        """Dispatch one non-final_answer tool call end-to-end.

        Registry dispatch, UI lifecycle updates, unlock draining, special-
        tool UI (skill/tree), telemetry, stagnation recording, and result
        archival. Returns (result_compact, unlocked_now, is_error, target, elapsed_ms).

        `args` is the tool-call arguments already parsed once by
        `tool_parser.sanitize_json_arguments` — reused here instead of
        re-parsing JSON at each consumer.
        """
        target = self._resolve_target(args, tool_name=tool_name)

        self.ui.update_status(state=f"Executing {tool_name}")
        self.ui.create_streaming_terminal(tc.get("id", ""), tool_name, target)

        # ── Approval gate (Human-in-the-Loop) ────────────────────────
        if self._is_gated_tool(tool_name):
            call_id = tc.get("id", "")
            kwargs = {}
            if tool_name in self._FILE_EDIT_TOOLS:
                from src.tools.builtin.file_ops import preview_file_operation

                diff_preview, sim_err = preview_file_operation(tool_name, args)
                if sim_err:
                    self.ui.stream_to_terminal(call_id, sim_err)
                    self.ui.print_tool_call(tool_name, target, "error", tool_call_id=call_id)
                    self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
                    if telemetry:
                        telemetry.emit(
                            "CHAT_TOOL_CALL",
                            tool_name=tool_name,
                            target=target,
                            status="error",
                            output_char_count=len(sim_err),
                        )
                    return sim_err, [], True, target, 0
                if diff_preview is not None:
                    kwargs["diff"] = diff_preview

            self.ui.request_tool_approval(call_id, tool_name, target, args, **kwargs)
            self.ui.update_status(state=f"Awaiting approval: {tool_name}")

            decision = await self.ui.wait_for_approval(call_id)

            if decision != "approve":
                reject_msg = "[TOOL SKIPPED] User rejected execution."
                self.ui.stream_to_terminal(call_id, reject_msg)
                self.ui.print_tool_call(tool_name, target, "error", tool_call_id=call_id)
                self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
                if telemetry:
                    telemetry.emit(
                        "CHAT_TOOL_CALL",
                        tool_name=tool_name,
                        target=target,
                        status="rejected",
                        output_char_count=len(reject_msg),
                    )
                return reject_msg, [], True, target, 0

            self.ui.update_status(state=f"Executing {tool_name}")

        start_time = time.perf_counter()
        tool_result = self.tool_registry.dispatch(tool_name, args)  # type: ignore
        if asyncio.iscoroutine(tool_result):
            tool_result = await tool_result
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        display_text = str(tool_result)
        if tool_name == "plan" and "[SYSTEM SUCCESS]" in display_text and "content" in args:
            display_text += f"\n\n--- Plan Content ---\n{args['content']}"

        is_error = tool_result.startswith("[TOOL ERROR]") or tool_result.startswith("[ERROR]")
        status = "error" if is_error else "success"

        stagnation.record_call(tool_name, args, tool_result)
        if tool_name not in self._BUDGET_EXEMPT_TOOLS:
            budget.use_tool()

        # Collect tools this call unlocked (load_skill calls unlock_tool
        # at execution time) so they land on the history entry as data.
        unlocked_now: list[str] = self.tool_registry.drain_unlock_events()

        self.ui.stream_to_terminal(tc.get("id", ""), display_text)
        self.ui.print_tool_call(tool_name, target, status, tool_call_id=tc.get("id", ""))
        self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
        for t_name in unlocked_now:
            self.ui.warn(f"Skill Unlocked Tool: {t_name}")

        self._render_special_tool_ui(tool_name, target, status, tool_result, args, turn_id)

        if telemetry:
            telemetry.emit("CHAT_TOOL_CALL", tool_name=tool_name, target=target, status=status, output_char_count=len(tool_result))

        result_compact = await self.scribe.archive_if_large(
            tool_name, tool_result, self.output_folder, self.max_tool_result_chars_base
        )

        return result_compact, unlocked_now, is_error, target, elapsed_ms

    def _append_tool_error(self, session_log: 'SessionLog', tc: dict, tool_name: str, result: str, timestamp: str, current_turn: int):
        session_log.append("tool", result, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"))

    def _speak(self, text: str) -> None:
        """Clean and queue text for TTS playback (see docs/TTS_CONVENTIONS.md).

        Called from two sites:
        - StreamHandler.on_tts_speak: voices agent commentary as it streams.
        - _handle_final_answer: voices the final_answer content.
        """
        if not self.enable_tts:
            return

        try:
            from src.audio.tts_engine import tts
            from src.audio.tts_parser import sanitize_text

            clean_text = sanitize_text(text)
            if not clean_text:
                return

            tts.speak_raw(clean_text)
        except Exception:
            pass

    _extract_suggested_next_steps = staticmethod(extract_suggested_next_steps)
    _extract_suggested_next_steps_and_clean = staticmethod(extract_suggested_next_steps_and_clean)

    def _handle_final_answer(
        self,
        arguments_raw: Any,
        session_log: 'SessionLog',
        timestamp: str,
        current_turn: int,
        tool_call_id: Optional[str] = None,
        fallback_text: Optional[str] = None,
        skipped_tool_calls: Optional[list[dict]] = None,
        telemetry: Optional['TelemetryEmitter'] = None,
        executed_call_ids: Optional[set[str | None]] = None,
    ) -> None:
        """Parse, persist, and present a final_answer response.

        Enforces the protocol invariant that tool events (final_answer followed by any
        trailing skipped calls in declaration order) and the final assistant message
        are persisted in exact wire sequence before presentation to the UI and TTS.
        """
        # 1. Parse arguments
        try:
            args = json.loads(arguments_raw) if isinstance(arguments_raw, str) else arguments_raw
            if isinstance(args, dict):
                final_text = args.get("content") or args.get("answer") or args.get("response") or args.get("text") or ""
                next_steps = args.get("next_steps", [])
                if isinstance(next_steps, str):
                    next_steps = [next_steps]
                elif not isinstance(next_steps, list):
                    next_steps = []
            else:
                final_text = str(arguments_raw)
                next_steps = []
        except Exception:
            final_text = str(arguments_raw)
            next_steps = []

        # Fallback to streamed text if final_answer arguments were empty or only contained next_steps
        if not final_text.strip() and fallback_text and fallback_text.strip():
            final_text = fallback_text.strip()

        # Sanitize any leaked tool call syntax from final_text as well
        cleaned_final_text, extra_next_steps = extract_suggested_next_steps_and_clean(final_text)
        final_text = cleaned_final_text
        if not next_steps and extra_next_steps:
            next_steps = extra_next_steps

        # 2. Persist protocol events in session log
        # First: Record the tool response for final_answer itself
        session_log.append(
            "tool", "Final answer delivered to the user.", timestamp, current_turn,
            name="final_answer", tool_call_id=tool_call_id,
        )
        if executed_call_ids is not None:
            executed_call_ids.add(tool_call_id)

        # Second: Close any trailing tool calls in the batch to maintain the OpenAI wire protocol
        # invariant: every declared tool_call must receive a matching role:tool response
        # in declared sequence before subsequent assistant messages or turns.
        if skipped_tool_calls:
            for skipped_tc in skipped_tool_calls:
                skipped_name = (
                    skipped_tc.get("function", {}).get("name", "unknown")
                    if isinstance(skipped_tc, dict)
                    else "unknown"
                )
                skipped_id = skipped_tc.get("id") if isinstance(skipped_tc, dict) else None
                session_log.append(
                    "tool",
                    "[TOOL SKIPPED] Execution aborted because final_answer concluded the turn.",
                    timestamp,
                    current_turn,
                    name=skipped_name,
                    tool_call_id=skipped_id,
                )
                if executed_call_ids is not None:
                    executed_call_ids.add(skipped_id)
                if telemetry:
                    telemetry.emit(
                        "CHAT_TOOL_CALL",
                        tool_name=skipped_name,
                        target="",
                        status="skipped",
                        output_char_count=0,
                    )

        # Third: Persist the assistant message containing the final response
        session_log.append("assistant", final_text, timestamp, current_turn)

        # 3. Present in UI & TTS
        self.ui.present_turn_response(final_text, title=self.citrine_model, next_steps=next_steps)
        if self.enable_tts:
            self._speak(final_text)

    def _resolve_target(self, args: dict, tool_name: str = "") -> str:
        """Render a short human-readable target label from already-parsed tool arguments.

        `args` is pre-parsed by the caller (see `_dispatch_tool_calls`) —
        argument JSON is parsed exactly once per dispatch, not re-parsed here.
        """
        try:
            if isinstance(args, dict):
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
                            from src.tools.tool_executor import get_executor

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
                elif tool_name == "add_user_profile_fact":
                    fact = str(args.get("fact", ""))
                    target = f"'{fact[:60]}...'" if len(fact) > 60 else f"'{fact}'"
                elif tool_name == "replace_user_profile_fact":
                    old_t = str(args.get("old_text", ""))
                    new_f = str(args.get("new_fact", ""))
                    target = f"'{old_t}' → '{new_f[:40]}...'" if len(new_f) > 40 else f"'{old_t}' → '{new_f}'"
                elif tool_name == "remove_user_profile_fact":
                    target = f"'{args.get('old_text', '')}'"
                elif tool_name == "run_python_snippet":
                    code = str(args.get("code", "")).strip()
                    first_line = code.split("\n", 1)[0]
                    target = f"{first_line[:60]}..." if len(first_line) > 60 else first_line
                else:
                    target = str(args.get("command") or args.get("code") or args.get("directory") or args.get("pattern") or args.get("func_name") or args.get("query") or args.get("name") or args.get("fact") or args.get("old_text") or "")

                if "action" in args:
                    target = f"{args['action']} {target}".strip()
                return target
        except Exception:
            pass
        return ""

    # ── Special-tool UI rendering ────────────────────────────────────────

    def _render_tool_error(self, call_id: str, tool_name: str, target: str, result_text: str, budget: TurnBudget) -> None:
        """Give a failed/unparseable tool call its own terminal widget."""
        self.ui.create_streaming_terminal(call_id, tool_name, target)
        self.ui.stream_to_terminal(call_id, result_text)
        self.ui.print_tool_call(tool_name, target, "error", tool_call_id=call_id)
        self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)

    def _render_special_tool_ui(self, tool_name: str, target: str, status: str, result: str, arguments_raw: Any, turn_id: str) -> None:
        """Post-tool decoration: skill label updates and directory trees."""
        target_clean = _LINES_SUFFIX_RE.sub("", target)

        if status == "success":
            skill_name = self._detect_skill_name(tool_name, target_clean)
            if skill_name is not None:
                try:
                    self.ui.set_turn(turn_id, skill_name.replace("-", " ").replace("_", " ").title())
                except Exception:
                    pass




    @staticmethod
    def _detect_skill_name(tool_name: str, target_clean: str) -> Optional[str]:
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
