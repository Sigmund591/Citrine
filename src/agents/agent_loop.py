# Citrine v0.1.5
# src/agents/agent_loop.py
# Version: 2
# Purpose: Bounded ReAct loop with Pydantic-validated tools, hash-based loop
#          detection, tool-result clearing, and streaming for terminal iterations.

import hashlib
import json
import uuid
import re

import time
import asyncio
from datetime import datetime
from typing import Any, Optional
import litellm

from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
from src.kernel.kernel_adapter import KernelAdapter  # noqa: E402
from src.core.schemas import KernelRequest  # noqa: E402
from src.core.telemetry import TelemetryEmitter  # noqa: E402
from src.tools.tool_executor import registry  # noqa: E402
from src.core import llm_utils  # noqa: E402
from src.core import config  # noqa: E402
from src.memory.memory_scribe import MemoryScribe  # noqa: E402

from src.agents.history import (
    clear_old_tool_uses,
    trim_request_messages,
    append_history,
    get_compressible_slice,
    apply_compression,
)  # noqa: E402
from src.agents.streaming import StreamHandler  # noqa: E402
from src.agents.middleware import PromptMiddleware  # noqa: E402


from src.agents.interfaces import AgentUIBridge  # noqa: E402


def _sig(name: str, args: Any) -> str:
    """Stable hash of (tool_name, args) for repeat-call detection."""
    if isinstance(args, str):
        try:
            args = json.loads(args) if args else {}
        except json.JSONDecodeError:
            args = {"_raw": args}
    if not isinstance(args, dict):
        args = {"_value": str(args)}
    payload = f"{name}|{json.dumps(args, sort_keys=True, default=str)}"
    return hashlib.sha1(payload.encode()).hexdigest()


class ReActAgent:
    def __init__(
        self,
        kernel: KernelAdapter,
        ui: AgentUIBridge,
        scribe: MemoryScribe,
        tool_registry: Any = None,
        output_folder: str = "output",
    ):
        self.kernel = kernel
        self.ui = ui
        self.scribe = scribe
        self.output_folder = output_folder

        if tool_registry is None:
            tool_registry = registry
        self.tool_registry = tool_registry

        self.citrine_model = self.kernel.config["citrine_model"]
        self.context_window = self.kernel.config.get("context_window", 8192)
        self.max_output_tokens = self.kernel.config.get("max_output_tokens", 8192)
        self.enable_model_thinking = self.kernel.config.get(
            "enable_model_thinking", False
        )

        self.turn_tool_budget = self.kernel.config.get("turn_tool_budget", 15)
        self.turn_max_iterations = self.kernel.config.get("turn_max_iterations", 20)
        self.chat_temperature = self.kernel.config.get("chat_temperature", 0.5)

        self.repeat_intercept_threshold = int(
            config.get("memory.repeat_intercept_threshold", 2)
        )

        # Agent loop tunables from config.yaml -> agent:
        self.max_thinking_chars = int(config.get("agent.max_thinking_chars", 8000))
        self.final_response_chunk_size = int(config.get("agent.final_response_chunk_size", 30))
        self.max_tool_result_chars_base = int(config.get("agent.max_tool_result_chars", 12000))
        self.semantic_auto_inject_top_k = int(config.get("agent.semantic_auto_inject_top_k", 3))
        self.compression_threshold_pct = float(config.get("agent.compression_threshold_pct", 0.5))
        self.compression_compress_pct = float(config.get("agent.compression_compress_pct", 0.7))
        self.payload_token_threshold = int(config.get("agent.payload_token_threshold", 2000))

        self.middleware = PromptMiddleware(
            citrine_model=self.citrine_model,
            payload_token_threshold=self.payload_token_threshold
        )

        def on_stream_begin(title, kind, style):
            self.ui.stream_begin(title, kind=kind, style=style)

        def on_stream_chunk(text):
            self.ui.stream_chunk(text)

        def on_stream_finalize():
            self.ui.stream_finalize()

        def on_status_change(state=None, tps=None):
            if state is not None:
                self.ui.update_status(state=state)
            if tps is not None:
                self.ui.update_status(tps=tps)

        def on_tts_speak(text):
            from src.core.tts_engine import tts
            from src.core.tts_parser import clean_for_tts
            clean_text = clean_for_tts(text)
            if clean_text:
                tts.speak(clean_text)

        self.stream_handler = StreamHandler(
            kernel=self.kernel,
            citrine_model=self.citrine_model,
            context_window=self.context_window,
            on_stream_begin=on_stream_begin,
            on_stream_chunk=on_stream_chunk,
            on_stream_finalize=on_stream_finalize,
            on_status_change=on_status_change,
            on_tts_speak=on_tts_speak,
            stream_flush_ms=int(config.get("agent.stream_flush_ms", 150)),
            stream_telemetry_interval=int(config.get("agent.stream_telemetry_interval", 10)),
        )

    async def execute_turn(
        self,
        chat_history: list[dict[str, Any]],
        prompt_builder: Any,
        tool_executor: Any,
        turn_count: int,
        workspace_root: Path,
        install_dir: Path,
    ) -> None:
        turn_id = str(uuid.uuid4())

        turn_dir = self.scribe.create_turn_context(turn_id)
        tool_executor.session_dir = turn_dir / "tool_results"
        self.output_folder = str(turn_dir / "Artifacts")

        # Session tool scope: Clear previous tools, then re-unlock any from the current session history
        if hasattr(self.tool_registry, "clear_discovered_tools"):
            self.tool_registry.clear_discovered_tools()

        for msg in chat_history:
            if msg.get("role") == "tool":
                content = str(msg.get("content", ""))
                if "allowed-tools:" in content:
                    match = re.search(r"allowed-tools:\s*(.+)", content)
                    if match:
                        for t_name in re.findall(r"[\w_-]+", match.group(1)):
                            if hasattr(self.tool_registry, "unlock_tool"):
                                self.tool_registry.unlock_tool(t_name.strip())

        telemetry = TelemetryEmitter(turn_id, str(turn_dir))

        last = chat_history[-1] if chat_history else {}
        user_goal = str(last.get("raw_content", last.get("content", "Chat")))
        telemetry.emit("TURN_START", user_goal=user_goal, mode="execution")

        await self.scribe.log_raw_request(user_goal, turn_count)

        system_content = prompt_builder.build_master_index_prompt(
            workspace_root,
            install_dir,
            required_context=[],
            session_id=self.scribe.session_id,
        )
        # Level 3: Semantic Auto-Injection
        injected_memory = False
        semantic_injection_msg = None
        if len(user_goal) > 5 and tool_executor.semantic_manager is not None:
            self.ui.update_status(state="Indexing Workspace...")
            await tool_executor.semantic_manager.sync_index()
            self.ui.update_status(state="Searching Memory...")
            semantic_results = await tool_executor.semantic_manager.search(
                user_goal, top_k=self.semantic_auto_inject_top_k
            )
            if not semantic_results.startswith(
                "Error"
            ) and not semantic_results.startswith("No semantic results"):
                semantic_injection_msg = {"role": "user", "content": f"<semantic_memory_injection>\n{semantic_results}\n</semantic_memory_injection>"}
                injected_memory = True

        self.ui.set_turn(turn_id, "")

        await self.run_loop(
            turn_id,
            turn_dir,
            user_goal,
            telemetry,
            chat_history,
            system_content,
            injected_memory=injected_memory,
            semantic_injection_msg=semantic_injection_msg,
        )

        # Finalize turn (single write at turn end instead of per-tool-call)
        await self.scribe.write_turn(turn_dir, turn_id, user_goal, chat_history or [])
        telemetry.emit("TURN_END")



    def _handle_stuck_agent(
        self,
        clean_text: str,
        thinking: str,
        budget_failure: bool,
        thought_failure: bool,
        active_tool_budget: int,
    ) -> tuple[dict, list[dict], int | None]:
        MAX_THINKING_CHARS = self.max_thinking_chars

        # Determine if this was purely a thinking block
        is_pure_thought = not clean_text.strip()
        base_text = clean_text if not is_pure_thought else thinking

        # Preserve the beginning and end of the thought to maintain context
        excerpt = llm_utils.truncate_output(base_text, max_chars=MAX_THINKING_CHARS)

        if is_pure_thought:
            excerpt = f"[Internal Thought Process]\n{excerpt}"

        # Send the excerpt back as plain text to avoid early stop token issues with <think>
        assistant_msg = {"role": "assistant", "content": excerpt}

        user_msgs = []
        new_tools_used = None

        if budget_failure:
            user_msgs.append(
                {
                    "role": "user",
                    "content": (
                        "<system_notice>\nFAILED TO PROGRESS: ABSOLUTE TOOL BUDGET EXCEEDED. "
                        "Do NOT use tools. Think carefully to finalize your reasoning. "
                        "You MUST output a direct final response to the user NOW using the `final_response` tool.\n</system_notice>"
                    ),
                }
            )
            new_tools_used = active_tool_budget * 2
        elif thought_failure:
            user_msgs.append(
                {
                    "role": "user",
                    "content": (
                        "<system_notice>\nYou did not output any tool calls or text to the user. "
                        "If you need to gather information, use a tool now. "
                        "If you have all the information you need, output your final response to the user using the `final_response` tool.\n</system_notice>"
                    ),
                }
            )

        return assistant_msg, user_msgs, new_tools_used

    async def _compress_history_if_needed(self, chat_history: list[dict[str, Any]]):
        start_idx, end_idx, text_to_compress = get_compressible_slice(
            chat_history, self.context_window, threshold_pct=self.compression_threshold_pct, compress_pct=self.compression_compress_pct
        )
        if start_idx == -1:
            return

        self.ui.update_status(state="Compressing Context (50% threshold reached)")

        prompt = (
            "You are a context-compression engine. Summarize the following chronological conversation events and tool results into a dense, highly detailed technical summary.\n"
            "Preserve exact file paths, critical code snippets, error messages, and the current overall goal.\n"
            "Do not output pleasantries. Output ONLY the summary.\n\n"
            "=== CONVERSATION LOG TO COMPRESS ===\n"
            f"{text_to_compress}\n"
        )

        request = KernelRequest(
            messages=[{"role": "user", "content": prompt}],
            model=self.citrine_model,
            max_output_tokens=4096,
            context_window=self.context_window,
            temperature=0.3,
        )

        try:
            response = await self.kernel.generate(request)
            summary = response.text or "Compression failed."
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            current_turn = chat_history[-1].get("turn", 0) if chat_history else 0

            apply_compression(
                chat_history, start_idx, end_idx, summary, current_turn, timestamp
            )
            self.ui.warn(
                f"Context window reached 50%. Compressed {end_idx - start_idx + 1} older messages into a dense summary block."
            )
        except Exception as e:
            self.ui.error(f"Failed to compress history: {e}")

    async def run_loop(
        self,
        turn_id: str,
        turn_dir: Path,
        user_goal: str,
        telemetry: TelemetryEmitter,
        chat_history: list[dict[str, Any]],
        system_content: str,
        injected_memory: bool = False,
        semantic_injection_msg: Optional[dict[str, Any]] = None,
    ) -> None:
        """ReAct-style tool-aware chat agent loop."""
        telemetry.emit("AGENT_LOOP_START")

        system_content += (
            "\n\n<system_notice>\n"
            f"You have a live scratchpad at `.citrine/sessions/{self.scribe.session_id}/scratchpad.md`. "
            "Use the `update_scratchpad` tool to update this scratchpad "
            "as a running list of 'Things I am currently working on this hour'.\n"
            "</system_notice>"
        )

        tools_used = 0
        stranded_count = 0
        recent_sigs: list[list[str]] = []
        repeat_count = 0
        active_tool_budget = self.turn_tool_budget
        active_max_iterations = self.turn_max_iterations

        self.ui.update_tool_budget(tools_used, active_tool_budget)
        self.ui.begin_work_group(turn_number=0)

        if injected_memory:
            self.ui.info("🧠 Citrine recalled relevant memories based on your prompt.")

        if semantic_injection_msg:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            current_turn = chat_history[-1].get("turn", 0) if chat_history else 0
            append_history(chat_history, "user", semantic_injection_msg["content"], semantic_injection_msg["content"], timestamp, current_turn)

        try:
            for iteration in range(active_max_iterations):
                request_messages = self.middleware.format_request(
                    chat_history, system_content
                )

                loop_messages, budget_exhausted = self._prepare_iteration_messages(
                    request_messages, iteration, active_max_iterations, tools_used, active_tool_budget
                )

                request = KernelRequest(
                    messages=loop_messages,
                    model=self.citrine_model,
                    max_output_tokens=self.max_output_tokens,
                    context_window=self.context_window,
                    temperature=self.chat_temperature,
                    enable_thinking=self.enable_model_thinking,
                    tools=self.tool_registry.get_litellm_tools() if not budget_exhausted else None
                )

                if not budget_exhausted:
                    self.ui.update_status(state="Thinking")
                else:
                    self.ui.update_status(state="Finalizing")

                (
                    raw_text,
                    response_telemetry,
                    tool_calls,
                    thinking,
                    clean_text,
                ) = await self.stream_handler.stream_response(request)

                from src.kernel.tool_parser import extract_xml_tools
                tool_calls, clean_text, thinking = extract_xml_tools(
                    clean_text, thinking, tool_calls
                )

                if not tool_calls:
                    self.ui.update_status(state="Idle")

                self.ui.print_simple_telemetry(response_telemetry)

                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                current_turn = chat_history[-1].get("turn", 0) if chat_history else 0

                await self.scribe.log_raw_response(raw_text, current_turn, tool_calls)

                if tool_calls and tools_used < active_tool_budget * 2:
                    is_final_response, budget_blown, any_errors, tools_used, repeat_count, recent_sigs = await self._dispatch_tool_calls(
                        loop_messages, chat_history, tool_calls, clean_text, tools_used, active_tool_budget,
                        iteration, active_max_iterations, timestamp, current_turn, recent_sigs, repeat_count, turn_id, telemetry
                    )

                    if is_final_response or budget_blown:
                        break

                    if any_errors:
                        err_content = (
                            "<system_notice>\nTOOL EXECUTION FAILED. "
                            "One or more tools returned an error. Think carefully about WHY it failed. "
                            "If it was a simple typo or syntax error, correct your arguments and try again. "
                            "If the tool is the wrong approach entirely, attempt a different strategy.\n</system_notice>"
                        )
                        append_history(chat_history, "user", err_content, err_content, timestamp, current_turn)
                    continue

                failed_to_progress = False
                budget_failure = False
                thought_failure = False

                if tools_used >= active_tool_budget * 2 and not clean_text.strip():
                    self.ui.warn("Absolute tool budget exceeded, and model failed to output a final text response.")
                    failed_to_progress = True
                    budget_failure = True
                elif not tool_calls and not clean_text.strip():
                    self.ui.warn("Agent failed to output any tool calls or text response.")
                    failed_to_progress = True
                    thought_failure = True

                if failed_to_progress:
                    stranded_count += 1
                    if stranded_count > 3:
                        self.ui.warn("Agent terminally stuck. Breaking loop.")
                        break

                    ast_msg, usr_msgs, new_tools = self._handle_stuck_agent(
                        clean_text, thinking, budget_failure, thought_failure, active_tool_budget
                    )
                    append_history(chat_history, ast_msg["role"], ast_msg.get("content", ""), ast_msg.get("content", ""), timestamp, current_turn)
                    for um in usr_msgs:
                        append_history(chat_history, um["role"], um.get("content", ""), um.get("content", ""), timestamp, current_turn)
                    
                    if new_tools is not None:
                        tools_used = new_tools
                    continue

                self.ui.end_work_group()
                if clean_text.strip():
                    self.ui.mount_agent_response(clean_text, title=self.citrine_model)

                append_history(chat_history, "assistant", clean_text, clean_text, timestamp, current_turn)
                break

        except Exception as e:
            self.ui.end_work_group()
            self.ui.error(f"Chat Error: {e}")
            telemetry.emit("AGENT_LOOP_ERROR", error=str(e))
            try:
                await self.scribe.write_turn(turn_dir, turn_id, user_goal, chat_history)
            except Exception:
                pass
            return
    def _prepare_iteration_messages(
        self, request_messages: list[dict[str, Any]], iteration: int, active_max_iterations: int, tools_used: int, active_tool_budget: int
    ) -> tuple[list[dict[str, Any]], bool]:
        clear_old_tool_uses(
            request_messages,
            safe_token_threshold=max(4000, self.context_window - 1500),
        )
        trim_request_messages(
            request_messages,
            max_tokens=max(4000, self.context_window - 1000),
            model=self.citrine_model,
        )

        loop_messages = list(request_messages)
        budget_exhausted = (
            iteration == active_max_iterations - 1
            or tools_used >= active_tool_budget * 2
        )

        if budget_exhausted:
            loop_messages.append(
                {
                    "role": "user",
                    "content": (
                        "<system_notice>\nABSOLUTE TOOL BUDGET OR MAX ITERATIONS REACHED. You may NOT call any more tools. "
                        "Respond to the user NOW using ONLY the information you have already gathered.\n</system_notice>"
                    ),
                }
            )
        elif tools_used >= active_tool_budget:
            already_warned = any("begin converging" in m.get("content", "") for m in loop_messages)
            if not already_warned:
                loop_messages.append(
                    {
                        "role": "user",
                        "content": f"<system_notice>\nYou have used {tools_used} of ~{active_tool_budget} expected tools; begin converging.\n</system_notice>"
                    }
                )
        return loop_messages, budget_exhausted

    async def _dispatch_tool_calls(
        self, loop_messages: list[dict], chat_history: list[dict], tool_calls: list[dict], clean_text: str, tools_used: int,
        active_tool_budget: int, iteration: int, active_max_iterations: int, timestamp: str, current_turn: int,
        recent_sigs: list[list[str]], repeat_count: int, turn_id: str, telemetry: TelemetryEmitter
    ) -> tuple[bool, bool, bool, int, int, list[list[str]]]:
        import copy
        import json
        
        sanitized_tool_calls = []
        for tc in tool_calls:
            tc_copy = copy.deepcopy(tc)
            args_str = "{}"
            try:
                args_str = tc_copy.get("function", {}).get("arguments", "{}")
                if not isinstance(args_str, str):
                    args_str = json.dumps(args_str)
                json.loads(args_str)
            except json.JSONDecodeError:
                if "function" in tc_copy:
                    tc_copy["_citrine_error"] = f"[TOOL ERROR] arguments were not valid JSON: {args_str[:200]}"
                    tc_copy["function"]["arguments"] = "{}"
            sanitized_tool_calls.append(tc_copy)
        tool_calls = sanitized_tool_calls

        assistant_msg: dict = {
            "role": "assistant",
            "content": clean_text.strip(),
            "tool_calls": tool_calls,
        }
        loop_messages.append(assistant_msg)

        is_only_final = all(
            tc.get("function", {}).get("name") == "final_response"
            for tc in tool_calls if tc.get("type") != "error"
        )
        if not is_only_final:
            append_history(
                chat_history,
                "assistant",
                clean_text,
                clean_text,
                timestamp,
                current_turn,
                tool_calls=tool_calls,
            )

        any_errors = False
        is_final_response = False
        budget_blown = False
        current_turn_sigs: list[str] = []

        for tc in tool_calls:
            if (tools_used >= active_tool_budget * 2 or iteration >= active_max_iterations - 1):
                tool_name = tc.get("function", {}).get("name", "unknown") if isinstance(tc, dict) else "unknown"
                err_msg = "[TOOL ERROR] Absolute tool budget exceeded. Call aborted."
                err_boundary_id = uuid.uuid4().hex[:6]
                err_msg_wrapped = f"<tool_response_{err_boundary_id}>\n{err_msg}\n</tool_response_{err_boundary_id}>"

                loop_messages.append({
                    "role": "tool", "tool_call_id": tc.get("id"), "name": tool_name, "content": err_msg_wrapped
                })
                append_history(chat_history, "tool", err_msg_wrapped, err_msg_wrapped, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"))
                any_errors = True
                budget_blown = True
                continue

            if tc.get("_citrine_error"):
                tool_name = tc.get("function", {}).get("name", "unknown")
                tool_result = tc["_citrine_error"]
                self._handle_tool_ui_error(tc, tool_name, "JSON Parse", tool_result, tools_used, active_tool_budget)
                any_errors = True
                tools_used += 1
                repeat_count = 0
                self._append_tool_error(loop_messages, chat_history, tc, tool_name, tool_result, timestamp, current_turn, tools_used, active_tool_budget)
                continue
                
            if tc.get("type") == "error":
                tool_result = f"[TOOL ERROR] {tc.get('error')}"
                self._handle_tool_ui_error(tc, "system_parser", "Syntax", tool_result, tools_used, active_tool_budget)
                any_errors = True
                tools_used += 1
                repeat_count = 0
                self._append_tool_error(loop_messages, chat_history, tc, "system_parser", tool_result, timestamp, current_turn, tools_used, active_tool_budget)
                continue

            tool_name = tc.get("function", {}).get("name", "")
            arguments_raw = tc.get("function", {}).get("arguments", "{}")

            if tool_name == "final_response":
                self._handle_final_response(arguments_raw, chat_history, timestamp, current_turn)
                is_final_response = True
                break

            sig = _sig(tool_name, arguments_raw)
            target = self._resolve_target(arguments_raw)

            self.ui.update_status(state=f"Executing {tool_name}")
            self.ui.create_streaming_terminal(tc.get("id", ""), tool_name, target)
            start_ts = time.monotonic()
            
            tool_result = self.tool_registry.dispatch(tool_name, arguments_raw)  # type: ignore
            if asyncio.iscoroutine(tool_result):
                tool_result = await tool_result
            
            display_text = str(tool_result)
            if tool_name == "update_scratchpad" and "[SYSTEM SUCCESS]" in display_text:
                try:
                    args_for_target = json.loads(arguments_raw) if isinstance(arguments_raw, str) else arguments_raw
                    if isinstance(args_for_target, dict) and "content" in args_for_target:
                        display_text += f"\n\n--- Scratchpad Content ---\n{args_for_target['content']}"
                except Exception:
                    pass

            self.ui.stream_to_terminal(tc.get("id", ""), display_text)
            duration_ms = int((time.monotonic() - start_ts) * 1000)

            is_error = tool_result.startswith("[TOOL ERROR]") or tool_result.startswith("[ERROR]")
            status = "error" if is_error else "success"

            normalized_result = re.sub(r'\d+', '', tool_result)
            result_hash = hashlib.sha1(normalized_result.encode("utf-8", errors="ignore")).hexdigest()
            current_turn_sigs.append(f"{sig}|{result_hash}")

            if is_error:
                any_errors = True
            tools_used += 1

            self.ui.print_tool_call(
                tool_name, target, len(tool_result), status, budget=active_tool_budget - tools_used, content=tool_result, duration_ms=duration_ms
            )
            self.ui.update_tool_budget(tools_used, active_tool_budget)
            
            self._handle_special_tool_ui(tool_name, target, status, tool_result, arguments_raw, turn_id)

            telemetry.emit("CHAT_TOOL_CALL", tool_name=tool_name, target=target, status=status, output_char_count=len(tool_result))

            tool_result_compact = await self._truncate_and_save_tool_result(loop_messages, tool_name, tool_result)

            boundary_id = uuid.uuid4().hex[:6]
            tool_result_wrapped = (
                f"[Metadata: Time={datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Turn={current_turn} | Tools={tools_used}/{active_tool_budget}]\n"
                f"<tool_response_{boundary_id}>\n{tool_result_compact}\n</tool_response_{boundary_id}>"
            )

            loop_messages.append({"role": "tool", "tool_call_id": tc.get("id"), "name": tool_name, "content": tool_result_wrapped})
            append_history(chat_history, "tool", tool_result_wrapped, tool_result_wrapped, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"))

        if not is_final_response and not budget_blown:
            if current_turn_sigs in recent_sigs and current_turn_sigs:
                repeat_count += 1
            else:
                repeat_count = 0
                
            recent_sigs.append(current_turn_sigs)
            if len(recent_sigs) > 4:
                recent_sigs.pop(0)
                if repeat_count >= self.repeat_intercept_threshold:
                    self.ui.warn("Stagnant multi-tool loop detected.")
                    err_msg = (
                        "<system_notice>\nSTAGNANT LOOP DETECTED: You executed the exact same sequence of tools "
                        f"{repeat_count + 1} times consecutively, and the outputs were IDENTICAL every time. "
                        "If you are polling for a change, the state has not changed. If you made a typo, you failed to correct it. "
                        "Do not repeat this action again immediately. Rethink your approach.\n</system_notice>"
                    )
                    loop_messages.append({"role": "user", "content": err_msg})
                    append_history(chat_history, "user", err_msg, err_msg, timestamp, current_turn)
                    repeat_count = 0

        return is_final_response, budget_blown, any_errors, tools_used, repeat_count, recent_sigs

    def _handle_tool_ui_error(self, tc: dict, tool_name: str, target: str, result: str, tools_used: int, active_tool_budget: int):
        self.ui.create_streaming_terminal(tc.get("id", ""), tool_name, target)
        self.ui.stream_to_terminal(tc.get("id", ""), result)
        self.ui.print_tool_call(tool_name, target, len(result), "error", budget=active_tool_budget - (tools_used + 1), content=result)
        self.ui.update_tool_budget(tools_used + 1, active_tool_budget)

    def _append_tool_error(self, loop_messages: list, chat_history: list, tc: dict, tool_name: str, result: str, timestamp: str, current_turn: int, tools_used: int, active_tool_budget: int):
        err_boundary_id = uuid.uuid4().hex[:6]
        err_msg_wrapped = (
            f"[Metadata: Time={datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Turn={current_turn} | Tools={tools_used}/{active_tool_budget}]\n"
            f"<tool_response_{err_boundary_id}>\n{result}\n</tool_response_{err_boundary_id}>"
        )
        loop_messages.append({"role": "tool", "tool_call_id": tc.get("id"), "name": tool_name, "content": err_msg_wrapped})
        append_history(chat_history, "tool", err_msg_wrapped, err_msg_wrapped, timestamp, current_turn, name=tool_name, tool_call_id=tc.get("id"))

    def _handle_final_response(self, arguments_raw: Any, chat_history: list, timestamp: str, current_turn: int):
        import json
        try:
            args = json.loads(arguments_raw) if isinstance(arguments_raw, str) else arguments_raw
            if isinstance(args, dict):
                final_text = args.get("content", "")
                next_steps = args.get("next_steps", [])
            else:
                final_text = str(arguments_raw)
                next_steps = []
        except Exception:
            final_text = str(arguments_raw)
            next_steps = []

        self.ui.end_work_group()
        self.ui.mount_agent_response(final_text, title=self.citrine_model, next_steps=next_steps)
        
        try:
            from src.core.tts_engine import tts
            from src.core.tts_parser import clean_for_tts
            clean_text_tts = clean_for_tts(final_text)
            if clean_text_tts:
                tts.speak(clean_text_tts)
        except Exception:
            pass

        append_history(chat_history, "assistant", final_text, final_text, timestamp, current_turn)

    def _resolve_target(self, arguments_raw: Any) -> str:
        import json
        try:
            args = json.loads(arguments_raw) if isinstance(arguments_raw, str) else arguments_raw
            if isinstance(args, dict):
                if "path" in args:
                    target = str(args["path"])
                    s_line, e_line = args.get("start_line"), args.get("end_line")
                    if s_line is not None or e_line is not None:
                        target += f" (Lines {s_line or '?'}→{e_line or '?'})"
                    return target
                
                target = str(args.get("directory") or args.get("skill_name") or args.get("pattern") or args.get("func_name") or args.get("query") or "")
                if "action" in args:
                    target = f"{args['action']} {target}".strip()
                return target
        except Exception:
            pass
        return ""

    def _handle_special_tool_ui(self, tool_name: str, target: str, status: str, tool_result: str, arguments_raw: Any, turn_id: str):
        target_clean = re.sub(r"\s*\(Lines.*?\)$", "", target)
        if (tool_name in ("read_file", "file_system_op") and "skills/" in target_clean.replace("\\", "/") and target_clean.endswith("SKILL.md")) or tool_name == "load_skill":
            if status == "success":
                try:
                    if tool_name == "load_skill":
                        skill_name = target_clean
                    else:
                        parts = target_clean.replace("\\", "/").split("/")
                        skill_name = parts[-2] if len(parts) >= 2 else "Unknown"

                    self.ui.set_turn(turn_id, skill_name.replace("-", " ").replace("_", " ").title())
                    
                    match = re.search(r"\[UNLOCKED_TOOLS:\s*([^\]]+)\]", tool_result)
                    if not match:
                        match = re.search(r"allowed-tools:\s*(.+)", tool_result)
                    if match:
                        for t_name in re.findall(r"[\w_-]+", match.group(1)):
                            if hasattr(self.tool_registry, "unlock_tool"):
                                self.tool_registry.unlock_tool(t_name.strip())
                                self.ui.warn(f"Skill Unlocked Tool: {t_name.strip()}")
                except Exception:
                    pass

        if (tool_name == "list_dir" or (tool_name == "file_system_op" and '"action": "list"' in str(arguments_raw))) and status == "success":
            self.ui.print_directory_tree(target, tool_result)

    async def _truncate_and_save_tool_result(self, loop_messages: list, tool_name: str, tool_result: str) -> str:
        current_tokens = sum(m.get("_tokens", len(str(m.get("content", ""))) // 3 + 50) for m in loop_messages)
        safe_token_budget = max(1000, self.context_window - current_tokens - 1000)
        max_chars = min(self.max_tool_result_chars_base, safe_token_budget * 3)
        
        if len(tool_result) > max_chars and tool_name not in ("read_file", "file_system_op"):
            safe_name = f"tool_out_{tool_name}_{uuid.uuid4().hex[:8]}.txt"
            tool_results_path = str(Path(self.output_folder).parent / "tool_results")
            out_path = await self.scribe.write_artifact(safe_name, tool_result, tool_results_path)

            compact = llm_utils.truncate_output(tool_result, max_chars=max_chars)
            return compact + f"\n<system_notice>OUTPUT TOO LARGE: The full output ({len(tool_result)} chars) was saved to {out_path}. Do not re-run the same command. Instead, use grep/search tools, or read specific line ranges.</system_notice>\n"
        
        return tool_result
