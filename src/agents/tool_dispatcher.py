# Citrine
# src/agents/tool_dispatcher.py
# Purpose: Execute tool batches, enforce HITL approval gates, and persist wire-protocol events.
# Owns: Tool execution, wire event ordering, trailing-call closeout, and tool terminal UI rendering.
# Does NOT own: Loop iteration state (TurnBudget), LLM streaming, or prompt construction.

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from src.agents.hitl import BUDGET_EXEMPT_TOOLS, ToolApprovalGate
from src.agents.response_parser import resolve_final_answer
from src.agents.session_log import SessionLog, ToolResultFormatter
from src.agents.tool_target import render_special_tool_ui, resolve_target
from src.core.schemas import SanitizedToolCall, ToolCall, ToolExecutionResult
from src.tools.tool_parser import sanitize_json_arguments, unwrap_tool_call

if TYPE_CHECKING:
    from src.agents.interfaces import AgentUIBridge
    from src.agents.stagnation import StagnationDetector
    from src.agents.turn_budget import TurnBudget
    from src.core.telemetry import TelemetryEmitter

logger = logging.getLogger("citrine.tool_dispatcher")


class ToolDispatcher:
    def __init__(
        self,
        ui: AgentUIBridge,
        tool_registry: Any,
        citrine_model: str,
        output_folder: str = "output",
        max_tool_result_chars_base: int = 12000,
        enable_tts: bool = False,
        speak_cb: Callable[[str], None] | None = None,
        archiver: Any = None,
        agent_parent: Any = None,
    ):
        self.ui = ui
        self.tool_registry = tool_registry
        self.citrine_model = citrine_model
        self.output_folder = output_folder
        self.max_tool_result_chars_base = max_tool_result_chars_base
        self.enable_tts = enable_tts
        self.speak_cb = speak_cb
        self.archiver = archiver
        self.agent_parent = agent_parent
        self.approval_gate = ToolApprovalGate(self.ui, self.tool_registry)

    async def dispatch_tool_calls(
        self,
        session_log: SessionLog,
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

        # Wire-clean copy replayed to providers without internal metadata keys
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
        executed_indices: set[int] = set()

        tool_result_formatter: ToolResultFormatter | None = None
        if self.archiver is not None:
            tool_result_formatter = ToolResultFormatter(
                output_folder=self.output_folder,
                max_chars=self.max_tool_result_chars_base,
                archiver=self.archiver,
            )

        try:
            for idx, tc in enumerate(sanitized):
                tc_id = tc.get("id") if isinstance(tc, dict) else None
                tool_name = (
                    tc.get("function", {}).get("name", "unknown")
                    if isinstance(tc, dict)
                    else "unknown"
                )
                args = tc.get("_parsed_arguments", {}) if isinstance(tc, dict) else {}
                if not isinstance(args, dict):
                    args = {}

                iter_tps = (
                    generation_telemetry.get("tps")
                    if generation_telemetry
                    else None
                )

                if tool_result := tc.get("_citrine_error"):
                    if (
                        tool_name not in BUDGET_EXEMPT_TOOLS
                        and tool_name != "final_answer"
                    ):
                        budget.use_tool()
                    self.render_tool_error(
                        tc.get("id", ""), tool_name, "JSON Parse", tool_result, budget, tps=iter_tps
                    )
                    any_errors = True
                    self.append_tool_error(
                        session_log, tc, tool_name, tool_result, timestamp, current_turn, tps=iter_tps
                    )
                    executed_call_ids.add(tc_id)
                    executed_indices.add(idx)
                    continue

                if tc.get("type") == "error":
                    tool_result = f"[TOOL ERROR] {tc.get('error')}"
                    if (
                        tool_name not in BUDGET_EXEMPT_TOOLS
                        and tool_name != "final_answer"
                    ):
                        budget.use_tool()
                    self.render_tool_error(
                        tc.get("id", ""), tool_name, "Syntax", tool_result, budget, tps=iter_tps
                    )
                    any_errors = True
                    self.append_tool_error(
                        session_log, tc, tool_name, tool_result, timestamp, current_turn, tps=iter_tps
                    )
                    executed_call_ids.add(tc_id)
                    executed_indices.add(idx)
                    continue

                # final_answer is the terminal contract deliverable — always honor it immediately,
                # even if preceding tool calls in the same batch exhausted the budget.
                if tool_name == "final_answer":
                    candidate_text, _ = resolve_final_answer(args, clean_text)

                    if not candidate_text:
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
                        self.append_tool_error(
                            session_log, tc, tool_name, err_msg, timestamp, current_turn, tps=iter_tps
                        )
                        executed_call_ids.add(tc_id)
                        executed_indices.add(idx)
                        any_errors = True
                        if budget.record_strand_and_check_terminal():
                            budget_blown = True
                            break
                        continue

                    fa_handler = getattr(self.agent_parent, "_handle_final_answer", self.handle_final_answer) if self.agent_parent else self.handle_final_answer
                    fa_handler(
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
                    executed_indices.update(range(idx, len(sanitized)))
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
                    executed_indices.add(idx)
                    any_errors = True
                    budget_blown = True
                    continue

                exec_handler = getattr(self.agent_parent, "_execute_single_tool_call", self.execute_single_tool_call) if self.agent_parent else self.execute_single_tool_call
                exec_res = await exec_handler(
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
                executed_indices.add(idx)
        finally:
            # Wire protocol invariant safeguard:
            # If dispatch was interrupted (exception, cancellation, error in single tool execution),
            # guarantee that every tool_call in this batch receives a matching role: "tool" response.
            for idx, tc in enumerate(sanitized):
                if idx not in executed_indices:
                    tc_id = tc.get("id") if isinstance(tc, dict) else None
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
                    executed_indices.add(idx)
                    executed_call_ids.add(tc_id)

        if not is_final_answer and not budget_blown:
            warning = stagnation.check_iteration()
            if warning:
                self.ui.warn("Stagnant multi-tool loop detected.")
                session_log.append("system_notice", warning, timestamp, current_turn)

        return is_final_answer, budget_blown, any_errors

    async def execute_single_tool_call(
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
        """Dispatch one non-final_answer tool call end-to-end."""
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
                effective_args = decision.modified_args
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

        # Collect tools this call unlocked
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

    def handle_final_answer(
        self,
        arguments_raw: Any,
        session_log: SessionLog,
        timestamp: str,
        current_turn: int,
        tool_call_id: str | None = None,
        fallback_text: str | None = None,
        skipped_tool_calls: list[SanitizedToolCall] | None = None,
        telemetry: TelemetryEmitter | None = None,
        executed_call_ids: set[str | None] | None = None,
        generation_telemetry: dict[str, Any] | None = None,
    ) -> None:
        """Parse, persist, and present a final_answer response."""
        final_text, next_steps = resolve_final_answer(arguments_raw, fallback_text)

        if not final_text.strip():
            logger.warning(
                "Turn %s: handle_final_answer received empty content; skipping UI presentation.",
                current_turn,
            )
            return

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

        final_tps = (
            round(generation_telemetry["tps"], 1)
            if generation_telemetry and "tps" in generation_telemetry and generation_telemetry["tps"] is not None
            else None
        )
        session_log.record_final_answer(
            tool_call_id, final_text, next_steps, timestamp, current_turn, tps=final_tps
        )

        kwargs = {}
        if generation_telemetry is not None:
            kwargs["telemetry"] = generation_telemetry
        self.ui.present_turn_response(
            final_text,
            title=self.citrine_model,
            next_steps=next_steps,
            **kwargs,
        )
        if self.enable_tts and self.speak_cb:
            self.speak_cb(final_text)

    def deliver_plain_text_response(
        self,
        payload: dict[str, Any],
        session_log: SessionLog,
        timestamp: str,
        current_turn: int,
        thinking: str = "",
        generation_telemetry: dict[str, Any] | None = None,
    ) -> None:
        """Deliver a plain-text reply through the standard final_answer path."""
        call_id = f"call_synth_{uuid.uuid4().hex[:8]}"
        tps = (generation_telemetry or {}).get("tps")
        session_log.append(
            "assistant",
            "",
            timestamp,
            current_turn,
            tool_calls=[
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": "final_answer", "arguments": "{}"},
                }
            ],
            thinking=thinking or None,
            tps=round(tps, 1) if tps is not None else None,
        )
        self.handle_final_answer(
            payload,
            session_log,
            timestamp,
            current_turn,
            tool_call_id=call_id,
            generation_telemetry=generation_telemetry,
        )

    def render_tool_error(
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

    def append_tool_error(
        self,
        session_log: SessionLog,
        tc: ToolCall,
        tool_name: str,
        result: str,
        timestamp: str,
        current_turn: int,
        tps: float | None = None,
    ) -> None:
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
