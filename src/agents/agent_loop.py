# Citrine
# src/agents/agent_loop.py
# Purpose: Bounded ReAct execution loop — iterates LLM ↔ tool dispatch until
#          the model calls `final_answer` or the budget is exhausted. `ReActAgent.set_model()`
#          is the authority for synchronizing runtime model identity across citrine_model,
#          stream_handler, and dispatcher.
#

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from src.agents.hitl import (
    CHAT_MODE_TOOLS,
    ToolApprovalGate,
)
from src.agents.interfaces import AgentUIBridge
from src.agents.llm_adapter import LLMAdapter
from src.agents.response_parser import (
    extract_suggested_next_steps_and_clean,
)
from src.agents.session_log import SessionLog, merge_consecutive_user_messages
from src.agents.stagnation import StagnationDetector
from src.agents.streaming import StreamHandler
from src.agents.tool_dispatcher import ToolDispatcher
from src.agents.turn_bootstrap import bootstrap_turn
from src.agents.turn_budget import TurnBudget
from src.agents.turn_recovery import build_stuck_recovery_messages
from src.core import config
from src.core.schemas import (
    LLMRequest,
)
from src.core.telemetry import TelemetryEmitter
from src.memory.memory_scribe import MemoryScribe
from src.tools.registry import registry
from src.tools.tool_parser import (
    extract_xml_tools,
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

        self.citrine_model = config.get_active_model(getattr(self.llm, "config", None))
        self.context_window = config.get_active_context_window(getattr(self.llm, "config", None))
        self.max_output_tokens = config.get_active_max_output_tokens(getattr(self.llm, "config", None))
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
            on_tts_speak=(lambda text: self._speak(text)) if self.enable_tts else None,
            stream_flush_ms=int(config.get("agent.stream_flush_ms", 150)),
            stream_telemetry_interval=int(
                config.get("agent.stream_telemetry_interval", 10)
            ),
        )

        self.dispatcher = ToolDispatcher(
            ui=self.ui,
            tool_registry=self.tool_registry,
            citrine_model=self.citrine_model,
            output_folder=self.output_folder,
            max_tool_result_chars_base=self.max_tool_result_chars_base,
            enable_tts=self.enable_tts,
            speak_cb=self._speak,
            archiver=self.scribe.archive_if_large if self.scribe else None,
            agent_parent=self,
        )

    @property
    def enable_model_thinking(self) -> bool:
        return bool(self.llm.config.get("enable_model_thinking", False))

    @enable_model_thinking.setter
    def enable_model_thinking(self, val: bool) -> None:
        self.llm.config["enable_model_thinking"] = val

    @property
    def reasoning_effort(self) -> str | None:
        return self.llm.config.get("reasoning_effort")

    @property
    def reasoning_tokens(self) -> int | None:
        return self.llm.config.get("reasoning_tokens")

    @property
    def backend(self) -> str:
        backend_attr = getattr(self.llm, "backend", None)
        if isinstance(backend_attr, str):
            return backend_attr
        return config.get_active_backend(
            getattr(self.llm, "config", None), model=self.citrine_model
        )

    def set_model(self, model_name: str) -> None:
        """Update model identity and token limits across agent, dispatcher, and stream handler."""
        self.citrine_model = model_name
        if hasattr(self, "stream_handler"):
            self.stream_handler.citrine_model = model_name
        if hasattr(self, "dispatcher"):
            self.dispatcher.citrine_model = model_name

        llm_cfg = getattr(self.llm, "config", None)
        if llm_cfg:
            limits = config.get_model_limits(llm_cfg)
            self.context_window = limits["context_window"]
            self.max_output_tokens = limits["max_output_tokens"]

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
                model=self.citrine_model,
                backend=getattr(self.llm, "backend", None),
                llm_config=getattr(self.llm, "config", None),
                context_window=self.context_window,
            )

            self.output_folder = str(setup.turn_dir / "Artifacts")
            self.dispatcher.output_folder = self.output_folder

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
        return build_stuck_recovery_messages(
            clean_text,
            thinking,
            budget_failure,
            thought_failure,
            budget,
            max_thinking_chars=self.max_thinking_chars,
        )

    @property
    def approval_gate(self) -> ToolApprovalGate:
        return self.dispatcher.approval_gate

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

                # Structural backstop: when finalization is forced (tools
                # stripped) or the agent just stranded a pure-thought turn,
                # disable the think channel so the answer CANNOT be buried
                # in a <think> block.
                think_allowed = (
                    self.enable_model_thinking
                    and not budget_exhausted
                    and budget.stranded_count == 0
                )

                request = LLMRequest(
                    messages=loop_messages,
                    model=self.citrine_model,
                    backend=self.backend,
                    max_output_tokens=self.max_output_tokens,
                    context_window=self.context_window,
                    temperature=self.chat_temperature,
                    enable_thinking=think_allowed,
                    reasoning_effort=(
                        self.llm.config.get("reasoning_effort")
                        if think_allowed
                        else ("none" if (budget_exhausted or budget.stranded_count > 0) else None)
                    ),
                    reasoning_tokens=(
                        self.llm.config.get("reasoning_tokens")
                        if think_allowed
                        else None
                    ),
                    tools=(
                        None
                        if budget_exhausted
                        else (
                            self._get_chat_mode_tools()
                            if active_mode == "chat"
                            else self.tool_registry.get_litellm_tools()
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
                current_turn = session_log.latest_turn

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

                    if is_final_answer:
                        break

                    if budget_blown:
                        can_finalize = (
                            iteration + 1 < budget.max_iterations
                            and budget.stranded_count <= 3
                        )
                        if can_finalize:
                            budget.force_exhaust()
                            continue

                        telemetry.emit(
                            "AGENT_TERMINALLY_STUCK",
                            turn_id=turn_id,
                            stranded_count=budget.stranded_count,
                            finish_reason=finish_reason,
                        )
                        self.ui.end_work_group()
                        abort_reason = (
                            "Agent terminally stuck: Repeated empty final_answer calls."
                            if budget.stranded_count > 3
                            else "Maximum turn iterations and tool budget exhausted before producing a final response."
                        )
                        self.ui.error(f"[Turn Aborted] {abort_reason}")
                        session_log.append(
                            "system_notice",
                            f"[TURN ABORTED] {abort_reason}",
                            timestamp,
                            current_turn,
                        )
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

                # Text that is only leaked tool syntax cleans to nothing; synthesizing a
                # final_answer for it would leave an unanswered call and show no reply.
                delivered_text, extracted_next_steps = (
                    extract_suggested_next_steps_and_clean(clean_text)
                )
                if delivered_text.strip():
                    self._deliver_plain_text_response(
                        {"content": delivered_text, "next_steps": extracted_next_steps},
                        session_log,
                        timestamp,
                        current_turn,
                        thinking=thinking,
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
        return merge_consecutive_user_messages(loop_messages), budget_exhausted

    async def _dispatch_tool_calls(self, *args, **kwargs):
        return await self.dispatcher.dispatch_tool_calls(*args, **kwargs)

    async def _execute_single_tool_call(self, *args, **kwargs):
        return await self.dispatcher.execute_single_tool_call(*args, **kwargs)

    def _append_tool_error(self, *args, **kwargs):
        return self.dispatcher.append_tool_error(*args, **kwargs)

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

    def _deliver_plain_text_response(self, *args, **kwargs):
        return self.dispatcher.deliver_plain_text_response(*args, **kwargs)

    def _handle_final_answer(self, *args, **kwargs):
        return self.dispatcher.handle_final_answer(*args, **kwargs)

    def _render_tool_error(self, *args, **kwargs):
        return self.dispatcher.render_tool_error(*args, **kwargs)
