# Citrine
# src/agents/agent_loop.py
# Purpose: Bounded ReAct execution loop — iterates LLM ↔ tool dispatch until
#          the model calls `final_answer` or the budget is exhausted.
#

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, cast

from src.agents.hitl import (
    BUDGET_EXEMPT_TOOLS,
    CHAT_MODE_TOOLS,
    ToolApprovalGate,
)
from src.agents.interfaces import AgentUIBridge
from src.agents.llm_adapter import LLMAdapter
from src.agents.response_parser import extract_suggested_next_steps_and_clean
from src.agents.session_log import SessionLog, ToolResultFormatter
from src.agents.stagnation import StagnationDetector
from src.agents.streaming import StreamHandler
from src.agents.tool_target import render_special_tool_ui, resolve_target
from src.agents.turn_bootstrap import bootstrap_turn
from src.agents.turn_budget import TurnBudget
from src.core import config
from src.core.schemas import (
    LLMRequest,
    SanitizedToolCall,
    ToolCall,
    ToolExecutionResult,
)
from src.core.telemetry import TelemetryEmitter
from src.memory.memory_scribe import MemoryScribe
from src.tools.tool_executor import registry
from src.tools.tool_parser import (
    extract_xml_tools,
    sanitize_json_arguments,
    unwrap_tool_call,
)
from src.tools.workspace_context import session_scope
from src.utils import llm_utils

logger = logging.getLogger("citrine.agent_loop")

__all__ = ["ReActAgent"]


class ReActAgent:
    def __init__(
        self,
        llm: LLMAdapter,
        ui: AgentUIBridge,
        scribe: MemoryScribe,
        tool_registry: Any = None,
        output_folder: str = "output",
        enable_tts: bool | None = None,
    ):
        self.llm = llm
        self.ui = ui
        self.scribe = scribe
        self.output_folder = output_folder
        self.enable_tts = (
            enable_tts
            if enable_tts is not None
            else bool(config.get("tts.auto_speak", False))
        )

        if tool_registry is None:
            tool_registry = registry
        self.tool_registry = tool_registry

        self.citrine_model = self.llm.config["citrine_model"]
        self.context_window = self.llm.config.get("context_window", 8192)
        self.max_output_tokens = self.llm.config.get("max_output_tokens", 8192)
        self.enable_model_thinking = self.llm.config.get(
            "enable_model_thinking", False
        )

        self.turn_tool_budget = config.get("agent.turn_tool_budget", 15)
        self.turn_hard_tool_budget = config.get(
            "agent.turn_hard_tool_budget", self.turn_tool_budget * 2
        )
        self.turn_max_iterations = config.get("agent.turn_max_iterations", 20)
        self.chat_temperature = self.llm.config.get("chat_temperature", 0.5)

        self.repeat_intercept_threshold = int(
            config.get("memory.repeat_intercept_threshold", 2)
        )

        # Agent loop tunables from config.yaml -> agent:
        self.max_thinking_chars = int(config.get("agent.max_thinking_chars", 8000))
        self.max_tool_result_chars_base = int(
            config.get("agent.max_tool_result_chars", 12000)
        )
        self.payload_token_threshold = int(
            config.get("agent.payload_token_threshold", 2000)
        )

        self.stream_handler = StreamHandler(
            llm=self.llm,
            ui=self.ui,
            citrine_model=self.citrine_model,
            context_window=self.context_window,
            on_tts_speak=(lambda text: self._speak(text)) if self.enable_tts else None,
            stream_flush_ms=int(config.get("agent.stream_flush_ms", 150)),
            stream_telemetry_interval=int(
                config.get("agent.stream_telemetry_interval", 10)
            ),
        )

    async def execute_turn(
        self,
        session_log: "SessionLog",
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
                await self.scribe.write_turn(
                    setup.turn_dir, setup.turn_id, user_goal, session_log
                )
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
            assistant_msg = {
                "role": "assistant",
                "content": "[No response content generated]",
            }
            user_msgs = [
                {
                    "role": "system_notice",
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
            excerpt = (
                f"[Internal Thought Process — the user has NOT seen this]\n{excerpt}"
            )

        # Send the excerpt back as plain text to avoid early stop token issues with <think>
        assistant_msg = {"role": "assistant", "content": excerpt}

        # Nudges are recorded as kind="system_notice" events — the request projection
        # wraps them in <system_notice> and renders them as user role.
        user_msgs = []

        if budget_failure:
            user_msgs.append(
                {
                    "role": "system_notice",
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
                    "role": "system_notice",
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

    @property
    def approval_gate(self) -> ToolApprovalGate:
        return ToolApprovalGate(self.ui, self.tool_registry)

    def _get_chat_mode_tools(self) -> list[dict] | None:
        """Return the restricted tool schema for chat mode: only final_answer + web_search."""
        all_tools = self.tool_registry.get_litellm_tools()
        filtered = [
            t
            for t in all_tools
            if t.get("function", {}).get("name") in CHAT_MODE_TOOLS
        ]
        return filtered if filtered else None

    async def run_loop(
        self,
        turn_id: str,
        turn_dir: Path,
        user_goal: str,
        telemetry: TelemetryEmitter,
        session_log: "SessionLog",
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
                request_messages = session_log.to_request(
                    system_content,
                    self.context_window,
                    self.max_output_tokens,
                    payload_token_threshold=self.payload_token_threshold,
                    session_id=self.scribe.session_id
                    if isinstance(getattr(self.scribe, "session_id", None), str)
                    else None,
                )

                loop_messages, budget_exhausted = self._prepare_iteration_messages(
                    request_messages, iteration, budget
                )

                request = LLMRequest(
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
                        self._get_chat_mode_tools()
                        if active_mode == "chat"
                        else (
                            self.tool_registry.get_litellm_tools()
                            if not budget_exhausted
                            else None
                        )
                    ),
                )

                if not budget_exhausted:
                    self.ui.update_status(state="Thinking")
                else:
                    self.ui.update_status(state="Finalizing")

                est_tok = sum(
                    llm_utils.estimate_tokens(str(m.get("content", "")))
                    for m in loop_messages
                )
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

                finish_reason = (
                    response_telemetry.get("finish_reason")
                    if response_telemetry
                    else None
                )
                logger.info(
                    "Turn %s [Iter %d]: Stream completed in %.2fs (finish_reason=%s, tools=%d, text_len=%d, thought_len=%d)",
                    turn_id[:8],
                    iteration + 1,
                    response_telemetry.get("duration", 0)
                    if response_telemetry
                    else 0.0,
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

                    (
                        is_final_answer,
                        budget_blown,
                        any_errors,
                    ) = await self._dispatch_tool_calls(
                        session_log,
                        tool_calls,
                        clean_text,
                        budget,
                        stagnation,
                        iteration,
                        timestamp,
                        current_turn,
                        turn_id,
                        telemetry,
                        thinking=thinking,
                        generation_telemetry=response_telemetry,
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
                        session_log.append(
                            "system_notice", err_content, timestamp, current_turn
                        )
                    continue

                failed_to_progress = False
                budget_failure = False
                thought_failure = False

                if budget.hard_exhausted and not clean_text.strip():
                    self.ui.warn(
                        "Absolute tool budget exceeded, and model failed to output a final text response."
                    )
                    failed_to_progress = True
                    budget_failure = True
                elif not tool_calls and not clean_text.strip():
                    self.ui.warn(
                        "Agent failed to output any tool calls or text response."
                    )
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
                        session_log.append(
                            "system_notice",
                            f"[TURN ABORTED] {abort_reason}",
                            timestamp,
                            current_turn,
                        )
                        break

                    ast_msg, usr_msgs = self._handle_stuck_agent(
                        clean_text, thinking, budget_failure, thought_failure, budget
                    )
                    session_log.append(
                        ast_msg["role"],
                        ast_msg.get("content", ""),
                        timestamp,
                        current_turn,
                    )
                    for um in usr_msgs:
                        session_log.append(
                            um["role"], um.get("content", ""), timestamp, current_turn
                        )
                    continue

                if clean_text.strip():
                    synthetic_call_id = f"call_synth_{uuid.uuid4().hex[:8]}"
                    clean_text, extracted_next_steps = (
                        extract_suggested_next_steps_and_clean(clean_text)
                    )

                    # 1. Append assistant turn carrying synthetic tool call to satisfy protocol invariants
                    synth_tps = (
                        round(response_telemetry["tps"], 1)
                        if response_telemetry and "tps" in response_telemetry and response_telemetry["tps"] is not None
                        else None
                    )
                    session_log.append(
                        "assistant",
                        "",
                        timestamp,
                        current_turn,
                        tool_calls=[
                            {
                                "id": synthetic_call_id,
                                "type": "function",
                                "function": {
                                    "name": "final_answer",
                                    "arguments": json.dumps(
                                        {
                                            "content": clean_text,
                                            "next_steps": extracted_next_steps,
                                        }
                                    ),
                                },
                            }
                        ],
                        thinking=thinking or None,
                        tps=synth_tps,
                    )
                    # 2. Handle through standard final_answer delivery path (closes tool call,
                    # presents to UI with interactive next_steps buttons, invokes TTS)
                    self._handle_final_answer(
                        {"content": clean_text, "next_steps": extracted_next_steps},
                        session_log,
                        timestamp,
                        current_turn,
                        tool_call_id=synthetic_call_id,
                        generation_telemetry=response_telemetry,
                    )
                    if telemetry:
                        telemetry.emit("FINAL_ANSWER_SYNTHESIZED", turn=current_turn)
                else:
                    session_log.append(
                        "assistant",
                        clean_text,
                        timestamp,
                        current_turn,
                        thinking=thinking or None,
                    )
                break

        except Exception as e:
            # Crash recovery: ensure work group closes even on unhandled exceptions.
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
            already_warned = any(
                "begin converging" in m.get("content", "") for m in loop_messages
            )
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
        session_log: "SessionLog",
        tool_calls: list[ToolCall],
        clean_text: str,
        budget: TurnBudget,
        stagnation: StagnationDetector,
        iteration: int,
        timestamp: str,
        current_turn: int,
        turn_id: str,
        telemetry: TelemetryEmitter | None = None,
        thinking: str = "",
        generation_telemetry: dict[str, Any] | None = None,
    ) -> tuple[bool, bool, bool]:
        """Dispatch a list of tool calls, updating budget, stagnation, and session log.

        Returns:
            tuple[bool, bool, bool]: (is_final_answer, budget_blown, any_errors)
        """
        sanitized: list[SanitizedToolCall] = sanitize_json_arguments(tool_calls)

        # Persist a wire-clean copy: _parsed_arguments is an internal marker
        # (see sanitize_json_arguments) that must never leave this process —
        # these tool_calls get replayed verbatim as assistant tool_calls on
        # the next turn's request, and the OpenAI-style tool-calling schema
        # litellm normalizes every provider to doesn't tolerate unknown keys.
        persisted_tool_calls: list[ToolCall] = [
            cast(
                ToolCall,
                {k: v for k, v in tc.items() if not k.startswith("_")},
            )
            if isinstance(tc, dict)
            else tc
            for tc in sanitized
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

        tool_result_formatter: ToolResultFormatter | None = None
        if self.scribe is not None:
            tool_result_formatter = ToolResultFormatter(
                output_folder=self.output_folder,
                max_chars=self.max_tool_result_chars_base,
                archiver=self.scribe.archive_if_large,
            )

        try:
            for idx, tc in enumerate(sanitized):
                tc_id = tc.get("id") if isinstance(tc, dict) else None
                tool_name = (
                    tc.get("function", {}).get("name", "unknown")
                    if isinstance(tc, dict)
                    else "unknown"
                )
                # sanitize_json_arguments() above is the single deserialization
                # point — every tc here already carries its arguments pre-parsed.
                args = tc.get("_parsed_arguments", {}) if isinstance(tc, dict) else {}
                if not isinstance(args, dict):
                    args = {}

                iter_tps = (
                    generation_telemetry.get("tps")
                    if generation_telemetry
                    else None
                )
                if tc.get("_citrine_error"):
                    tool_result = tc["_citrine_error"]
                    if (
                        tool_name not in BUDGET_EXEMPT_TOOLS
                        and tool_name != "final_answer"
                    ):
                        budget.use_tool()
                    self._render_tool_error(
                        tc.get("id", ""), tool_name, "JSON Parse", tool_result, budget, tps=iter_tps
                    )
                    any_errors = True
                    self._append_tool_error(
                        session_log, tc, tool_name, tool_result, timestamp, current_turn, tps=iter_tps
                    )
                    executed_call_ids.add(tc_id)
                    continue

                if tc.get("type") == "error":
                    tool_result = f"[TOOL ERROR] {tc.get('error')}"
                    if (
                        tool_name not in BUDGET_EXEMPT_TOOLS
                        and tool_name != "final_answer"
                    ):
                        budget.use_tool()
                    self._render_tool_error(
                        tc.get("id", ""), tool_name, "Syntax", tool_result, budget, tps=iter_tps
                    )
                    any_errors = True
                    self._append_tool_error(
                        session_log, tc, tool_name, tool_result, timestamp, current_turn, tps=iter_tps
                    )
                    executed_call_ids.add(tc_id)
                    continue

                # final_answer is the terminal contract deliverable — always honor it immediately,
                # even if preceding tool calls in the same batch exhausted the budget.
                if tool_name == "final_answer":
                    candidate_text = ""
                    if isinstance(args, dict):
                        raw_candidate = (
                            args.get("content")
                            or args.get("answer")
                            or args.get("response")
                            or args.get("text")
                            or ""
                        )
                        candidate_text = str(raw_candidate)
                    elif args:
                        candidate_text = str(args)

                    if not candidate_text.strip() and clean_text.strip():
                        candidate_text = clean_text.strip()

                    if not candidate_text.strip():
                        thought_notice = (
                            " Your internal thought process was NOT seen by the user."
                            if thinking
                            else ""
                        )
                        err_msg = (
                            "[TOOL ERROR] final_answer was called with empty arguments (no 'content' provided)."
                            f"{thought_notice} You must deliver your complete response in the 'content' parameter "
                            "of final_answer (e.g. final_answer(content='...')) so the user can read it."
                        )
                        logger.warning(
                            "Turn %s [Iter %d]: final_answer called without content. Injecting recovery prompt.",
                            turn_id[:8],
                            iteration + 1,
                        )
                        self._append_tool_error(
                            session_log, tc, tool_name, err_msg, timestamp, current_turn, tps=iter_tps
                        )
                        executed_call_ids.add(tc_id)
                        any_errors = True
                        if budget.record_strand_and_check_terminal():
                            budget_blown = True
                            break
                        continue

                    self._handle_final_answer(
                        args,
                        session_log,
                        timestamp,
                        current_turn,
                        tc.get("id"),
                        fallback_text=clean_text,
                        skipped_tool_calls=sanitized[idx + 1 :],
                        telemetry=telemetry,
                        executed_call_ids=executed_call_ids,
                        generation_telemetry=generation_telemetry,
                    )
                    is_final_answer = True
                    break

                if budget.is_exhausted(iteration):
                    err_msg = (
                        "[TOOL ERROR] Absolute tool budget exceeded. Call aborted."
                    )

                    session_log.append(
                        "tool",
                        err_msg,
                        timestamp,
                        current_turn,
                        name=tool_name,
                        tool_call_id=tc.get("id"),
                        elapsed_ms=0,
                        tps=round(iter_tps, 1) if iter_tps is not None else None,
                    )
                    executed_call_ids.add(tc_id)
                    any_errors = True
                    budget_blown = True
                    continue

                exec_res = await self._execute_single_tool_call(
                    tc, tool_name, args, budget, stagnation, telemetry, turn_id,
                    generation_telemetry=generation_telemetry,
                )

                if exec_res.is_error:
                    any_errors = True

                await session_log.append_tool_result(
                    tool_name=tool_name,
                    result=exec_res,
                    timestamp=timestamp,
                    turn=current_turn,
                    formatter=tool_result_formatter,
                    name=tool_name,
                    tool_call_id=tc.get("id"),
                    tps=round(iter_tps, 1) if iter_tps is not None else None,
                )
                executed_call_ids.add(tc_id)
        finally:
            # Wire protocol invariant safeguard:
            # If dispatch was interrupted (exception, cancellation, error in single tool execution),
            # guarantee that every tool_call in this batch receives a matching role: "tool" response.
            for tc in sanitized:
                tc_id = tc.get("id") if isinstance(tc, dict) else None
                if tc_id not in executed_call_ids:
                    t_name = (
                        tc.get("function", {}).get("name", "unknown")
                        if isinstance(tc, dict)
                        else "unknown"
                    )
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
                session_log.append("system_notice", warning, timestamp, current_turn)

        return is_final_answer, budget_blown, any_errors

    async def _execute_single_tool_call(
        self,
        tc: SanitizedToolCall,
        tool_name: str,
        args: dict,
        budget: TurnBudget,
        stagnation: StagnationDetector,
        telemetry: TelemetryEmitter | None,
        turn_id: str,
        generation_telemetry: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Dispatch one non-final_answer tool call end-to-end.

        Registry dispatch, UI lifecycle updates, unlock draining, special-
        tool UI (skill/tree), telemetry, stagnation recording. Returns
        ToolExecutionResult(result, unlocked_tools, is_error, target, elapsed_ms).
        The caller (SessionLog via ToolResultFormatter) decides whether the raw
        result is archived before persistence.

        `args` is the tool-call arguments already parsed once by
        `tool_parser.sanitize_json_arguments` — reused here instead of
        re-parsing JSON at each consumer.
        """
        effective_tool, effective_args = unwrap_tool_call(tool_name, args)

        target = resolve_target(args, tool_name=tool_name)

        self.ui.update_status(state=f"Executing {effective_tool}")
        self.ui.create_streaming_terminal(tc.get("id", ""), effective_tool, target)

        # ── Approval gate (Human-in-the-Loop) ────────────────────────
        if self.approval_gate.is_gated(effective_tool):
            call_id = tc.get("id", "")
            decision = await self.approval_gate.request_and_wait_approval(
                call_id=call_id,
                tool_name=effective_tool,
                target=target,
                args=effective_args,
                budget=budget,
                telemetry=telemetry,
            )
            if not decision.approved:
                return ToolExecutionResult(
                    result=decision.reason or "[TOOL SKIPPED] User rejected execution.",
                    unlocked_tools=[],
                    is_error=True,
                    target=target,
                    elapsed_ms=0,
                )
            if decision.modified_args:
                mod_args = decision.modified_args
                if isinstance(mod_args, str):
                    try:
                        mod_args = json.loads(mod_args)
                    except (json.JSONDecodeError, TypeError):
                        pass
                if isinstance(mod_args, dict):
                    effective_args = mod_args
                    if tool_name == "call_tool":
                        args = {"name": effective_tool, "arguments": effective_args}
                    else:
                        args = effective_args
                    target = resolve_target(effective_args, tool_name=effective_tool)
                    if isinstance(tc, dict) and "function" in tc:
                        tc["function"]["arguments"] = json.dumps(args)
                        tc["_parsed_arguments"] = args

        start_time = time.perf_counter()
        tool_result = self.tool_registry.dispatch(tool_name, args)  # type: ignore
        if asyncio.iscoroutine(tool_result):
            tool_result = await tool_result
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        display_text = str(tool_result)
        if (
            effective_tool == "plan"
            and "[SYSTEM SUCCESS]" in display_text
            and "content" in effective_args
        ):
            display_text += f"\n\n--- Plan Content ---\n{effective_args['content']}"

        is_error = tool_result.startswith(("[TOOL ERROR]", "[ERROR]"))
        status = "error" if is_error else "success"
        if not is_error:
            budget.reset_strand()

        stagnation.record_call(effective_tool, effective_args, tool_result)
        if effective_tool not in BUDGET_EXEMPT_TOOLS:
            budget.use_tool()

        # Collect tools this call unlocked (load_skill calls unlock_tool
        # at execution time) so they land on the history entry as data.
        unlocked_now: list[str] = self.tool_registry.drain_unlock_events()

        self.ui.stream_to_terminal(tc.get("id", ""), display_text)
        tps_val = (
            generation_telemetry.get("tps")
            if generation_telemetry
            else None
        )
        self.ui.print_tool_call(
            effective_tool,
            target,
            status,
            tool_call_id=tc.get("id", ""),
            tps=tps_val,
            elapsed_ms=elapsed_ms,
        )
        self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
        for t_name in unlocked_now:
            self.ui.warn(f"Skill Unlocked Tool: {t_name}")

        render_special_tool_ui(self.ui, effective_tool, target, status, turn_id)

        if telemetry:
            telemetry.emit(
                "CHAT_TOOL_CALL",
                tool_name=effective_tool,
                target=target,
                status=status,
                output_char_count=len(tool_result),
            )

        return ToolExecutionResult(
            result=tool_result,
            unlocked_tools=unlocked_now,
            is_error=is_error,
            target=target,
            elapsed_ms=elapsed_ms,
        )

    def _append_tool_error(
        self,
        session_log: "SessionLog",
        tc: ToolCall,
        tool_name: str,
        result: str,
        timestamp: str,
        current_turn: int,
        tps: float | None = None,
    ):
        session_log.append(
            "tool",
            result,
            timestamp,
            current_turn,
            name=tool_name,
            tool_call_id=tc.get("id"),
            elapsed_ms=0,
            tps=round(tps, 1) if tps is not None else None,
        )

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

    def _handle_final_answer(
        self,
        arguments_raw: Any,
        session_log: "SessionLog",
        timestamp: str,
        current_turn: int,
        tool_call_id: str | None = None,
        fallback_text: str | None = None,
        skipped_tool_calls: list[SanitizedToolCall] | None = None,
        telemetry: Optional["TelemetryEmitter"] = None,
        executed_call_ids: set[str | None] | None = None,
        generation_telemetry: dict[str, Any] | None = None,
    ) -> None:
        """Parse, persist, and present a final_answer response.

        Enforces the protocol invariant that tool events (final_answer followed by any
        trailing skipped calls in declaration order) and the final assistant message
        are persisted in exact wire sequence before presentation to the UI and TTS.
        """
        # 1. Parse arguments
        try:
            args = (
                json.loads(arguments_raw)
                if isinstance(arguments_raw, str)
                else arguments_raw
            )
            if isinstance(args, dict):
                final_text = (
                    args.get("content")
                    or args.get("answer")
                    or args.get("response")
                    or args.get("text")
                    or ""
                )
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
        cleaned_final_text, extra_next_steps = extract_suggested_next_steps_and_clean(
            final_text
        )
        final_text = cleaned_final_text
        if not next_steps and extra_next_steps:
            next_steps = extra_next_steps

        if not final_text.strip():
            logger.warning(
                "Turn %s: _handle_final_answer received empty content; skipping UI presentation.",
                current_turn,
            )
            return

        # 2. Persist protocol events in session log
        # First: Record the tool response for final_answer itself
        session_log.append(
            "tool",
            "Final answer delivered to the user.",
            timestamp,
            current_turn,
            name="final_answer",
            tool_call_id=tool_call_id,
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
                skipped_id = (
                    skipped_tc.get("id") if isinstance(skipped_tc, dict) else None
                )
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
        final_tps = (
            round(generation_telemetry["tps"], 1)
            if generation_telemetry and "tps" in generation_telemetry and generation_telemetry["tps"] is not None
            else None
        )
        session_log.append("assistant", final_text, timestamp, current_turn, tps=final_tps)

        # 3. Present in UI & TTS
        kwargs = {}
        if generation_telemetry is not None:
            kwargs["telemetry"] = generation_telemetry
        self.ui.present_turn_response(
            final_text,
            title=self.citrine_model,
            next_steps=next_steps,
            **kwargs,
        )
        if self.enable_tts:
            self._speak(final_text)

    def _render_tool_error(
        self,
        call_id: str,
        tool_name: str,
        target: str,
        result_text: str,
        budget: TurnBudget,
        tps: float | None = None,
    ) -> None:
        """Give a failed/unparseable tool call its own terminal widget."""
        self.ui.create_streaming_terminal(call_id, tool_name, target)
        self.ui.stream_to_terminal(call_id, result_text)
        self.ui.print_tool_call(
            tool_name, target, "error", tool_call_id=call_id, tps=tps, elapsed_ms=0
        )
        self.ui.update_tool_budget(budget.tools_used, budget.soft_limit)
