# The ReAct Loop

How Citrine coordinates execution, handles tool dispatch, and manages context windows.

## Overview

![Citrine ReAct Execution Loop](../images/Citrine_ui_work_group.png)

Citrine's agent loop (`src/agents/agent_loop.py`) runs a structured Reason-Act cycle. It actively budgets context windows, breaks infinite loops, halts stranded runs, and streams reasoning traces to terminal and web interfaces.

We do not rely on language models to self-regulate. Constraints that can be enforced deterministically in Python are built into the loop architecture.

---

## Subsystem Architecture

The execution engine is split into dedicated, single-responsibility modules:

| Module | Responsibility |
| --- | --- |
| `agent_loop.py` | Orchestrates the turn lifecycle and drives the ReAct iteration loop (`ReActAgent.run_loop`). |
| `tool_dispatcher.py` | Manages tool execution, wire-protocol sequence invariants, trailing-call closeouts, and tool terminal rendering (`ToolDispatcher`). |
| `turn_recovery.py` | Generates prompt nudges, handles thought-process truncation, and structures `<system_notice>` recovery for stuck turns (`build_stuck_recovery_messages`). |
| `llm_adapter.py` | LiteLLM transport client, backend provider parameter mapping, retries, and thinking-channel control. |
| `prompt_builder.py` | Compiles the multi-mode system prompt from `.citrine/prompts/` with KV-cache prefix ordering. |
| `turn_budget.py` | State machine tracking soft (15) and hard (30) tool budgets, turn iterations, and the stranded counter (`record_strand_and_check_terminal()`, `reset_strand()`). |
| `hitl.py` | Human-in-the-Loop gating (`ToolApprovalGate`), unified diff generation, and confirmation polling. |
| `response_parser.py` | Cleans leaked XML/JSON tool parameters from assistant text and parses suggested next steps. |
| `tool_target.py` | Resolves human-readable labels for UI telemetry, detects skill activations, and unwraps `call_tool`. |
| `turn_bootstrap.py` | Pre-turn initialization: creates turn artifact folders, gathers git/environment status, and builds the prompt. |
| `stagnation.py` | Detects repetitive loops using digit-stripped output hashes. |
| `session_log.py` | Single source of truth for session history, event serialization, and disk archiving for large tool results. |
| `history.py` | Prunes and compacts conversation history to enforce context token budgets. |
| `streaming.py` | Aggregates streaming tokens, emits UI events, and feeds sanitized text to the TTS engine. |
| `interfaces.py` | Defines `AgentUIBridge`, the abstract protocol decoupling core loop logic from TUI and Web frontends. |

### Execution Pipeline

```text
User Input
    │
    ▼
execute_turn()
    │
    ├──► turn_bootstrap.bootstrap_turn()  ← Creates turn directory, gathers git/env, builds prompt
    │
    ▼
run_loop()                                ← Iteration driver (max 20 iterations)
    │
    ├──► SessionLog.to_request()          ← Derives request messages and trims to context budget
    │
    ├──► StreamHandler.stream_response()  ← Streams chunks to UI; calls LLMAdapter.generate_stream()
    │
    ├──► tool_target & response_parser    ← Unwraps call_tool, scrubs leaked XML tags, extracts next steps
    │
    ├──► ToolDispatcher.dispatch_tool_calls()
    │     ├──► ToolApprovalGate           ← Pauses for user approval on dangerous tools (bash, edits)
    │     ├──► ToolRegistry.dispatch()    ← Runs native tools or proxies to MCP providers
    │     └──► Wire Sequence Preservation ← Persists matching role:tool calls before turn closeout
    │
    ├──► StagnationDetector               ← Intercepts repeated commands and failing arguments
    │
    └──► Stuck-Agent Recovery             ← turn_recovery builds nudges; disables thinking or force-terminates
    │
    ▼
Turn Finalization                         ← Commits turn log, updates SQLite FTS5 index, fires TURN_END
```

---

## Turn Lifecycle

When a prompt enters `execute_turn()`, the engine runs three distinct phases:

### Phase 1: Setup (`turn_bootstrap.py`)

1. **Turn Directory:** Allocates an isolated folder (`.citrine/sessions/{session_id}/turns/{turn_id}/`) to store raw output, diffs, and oversized artifacts.
2. **Tool Reset & Replay:** Resets the per-turn tool budget counters via `TurnBudget`. Replays all structured `unlocked_tools` recorded in earlier session events so previously loaded skills stay unlocked across turn boundaries.
3. **Environment Gathering & Idle Gap Detection:** Probes current time, timezone, git status (branch + dirty file count), context window utilization, and workspace root.
   - **Tokenless Idle Gaps:** LLMs infer elapsed time from token volume (Token-Time Hypothesis, arXiv:2506.05790), leaving them blind to human idle gaps. If wall-clock time since the previous turn exceeds `agent.gap_annotation_threshold_seconds` (default 900s / 15m), `_humanize_idle_gap()` injects an explicit temporal anchor (`time_since_last_activity: "4 hours"`) into turn telemetry.
4. **Large Payload Auto-Framing:** If a user prompt exceeds `agent.payload_token_threshold` (default 2,000 tokens), `SessionLog._auto_frame_large_payloads()` wraps it in `<context_document name="...">` tags to keep pasted code or logs from blurring instruction boundaries.
5. **Memory Synchronization:** Rebuilds `MEMORY.md` if any memory files changed, keeping the system prompt index current.
6. **Prompt Assembly:** Calls `PromptBuilder` to stitch together the system prompt (identity, success criteria, memory files, and the session `<environment>` anchor). Per-turn telemetry is stamped on the user message separately.

### Phase 2: The ReAct Iteration Loop (`run_loop()`)

The core loop runs up to 20 iterations per turn, executing the following steps each round:

#### 1. Context Budgeting & Compaction (`history.py`)

Before calling the model, `manage_context_budget()` ensures the payload fits within `llm.context_window`:

- **Tier 1 (Tool Hollowing):** Clears historical tool responses while preserving call structure. `_build_hollow_stub()` extracts the first meaningful non-tag line and error status, replacing thousands of tokens with a compact ~20-token tombstone (`[Cleared | grep | 142 lines | OK | "def _init_schema..."]`). The model retains awareness of what succeeded or failed without re-running tools.
- **Tier 2 (Atomic Eviction):** Drops the oldest message groups if hollowing is not enough. Evictions drop the assistant call and all sibling tool responses together to prevent orphaned tool responses that cause API rejections. Plain user/assistant messages go in pairs so role alternation survives. The system message and the first user message are pinned. A one-line summary of each eviction lands in `<evicted_history>`.
- **Large Tool Result Archiving:** Outputs exceeding 12,000 characters are saved to disk under `turns/.../tool_results/`. The prompt receives a truncated excerpt with a path pointer.

#### 2. Model Transport, Adaptation & Streaming (`llm_adapter.py`)

The engine delegates network transport to `LLMAdapter.generate_stream()`:

- **Core Rule:** LiteLLM handles transport; Citrine handles agent policy. Payloads use strict Pydantic schemas (`LLMRequest`) and typed stream packets at the wire boundary.
- **Provider Normalization:**
  - **Ollama:** Strips `/v1` from base URLs and prefixes models with `ollama_chat/`. Resolves `keep_alive`, `num_keep`, and options. Fixes Ollama's duplicate `index=0` bug on parallel tool calls by re-indexing dynamically.
  - **Llama.cpp (llama-server):** Prefixes models with `openai/`, points to port `8080/v1`, and forwards sampling parameters (`min_p`, `top_k`, jinja `think`) through LiteLLM's `extra_body`.
  - **OpenAI & vLLM:** Supplies dummy API keys (`"dummy"`) for unauthenticated local endpoints so LiteLLM does not abort. Forwards `reasoning_effort` for reasoning models.
  - **Gemini:** Resolves `GEMINI_API_KEY` from configuration or environment.
  - **OpenRouter:** Prefixes models with `openrouter/`, resolves `OPENROUTER_API_KEY`, and injects standardized reasoning payloads (`extra_body.reasoning: {"effort": ..., "exclude": false}`). Injects `{"effort": "none", "exclude": true}` on stuck recovery turns.
  - **Anthropic:** Prefixes models with `anthropic/` and resolves `ANTHROPIC_API_KEY` from configuration or environment.
- **Thinking Channels:** Supports tri-state reasoning control:
  - `True`: Test-time reasoning enabled (DeepSeek-R1, QwQ).
  - `False`: Explicitly disabled during stuck recovery turns ("Think Lobotomy") to pull the model out of thought loops.
  - `None`: Thinking unsupported by model architecture.
- **Streaming Chunks:** Yields typed chunks to `StreamHandler`:
  1. `("thinking", text)`: Reasoning tokens routed to UI thought panels.
  2. `("agent", text)`: Visible prose flushed to the chat stream.
  3. `dict`: Terminal telemetry packet reporting `finish_reason`, token counts, `duration`, `total_duration`, `stream_duration`, and authoritative `tps`. When a provider strips usage chunks, `tps` falls back to estimated output tokens over elapsed time.
- **Burst Detection:** The adapter times the whole request (`total_duration`, from dispatch) and the stream itself (`stream_duration`, from the first chunk). Some routers buffer the full generation server-side and dump it in a few milliseconds (1,200 tokens in 56 ms reads as 22,000+ tok/s). A stream counts as a pre-buffered burst when it carries more than 20 completion tokens and meets any of these: 2 or fewer chunks, `stream_duration` under 0.2s, or a raw rate above 2,000 tok/s. For bursts, `duration` and `tps` use `total_duration`, which is the real generation time. Normal streams keep using `stream_duration`.
- **Usage Sanitization:** Non-numeric `usage.completion_tokens` values and non-string deltas are ignored, so a malformed provider chunk cannot crash telemetry.
- **Quiet Logs:** `litellm.suppress_debug_info = True` is set in `boot.sanitize_loggers()` and, unless `verbose` is on, in `LLMAdapter.__init__()`. That keeps LiteLLM's provider-catalog output off the terminal.
- **Live Rate Gauges:** `StreamHandler` estimates tokens from streamed text (`estimate_tokens()`) instead of counting SSE deltas. Routers like OpenRouter batch many tokens per delta, so chunk counting under-reports tok/s on exactly the backends that need the gauge most.
- **Network Resilience:**
  - Transient errors (HTTP 429, socket timeouts) back off using `Retry-After` headers or exponential backoff (capped at 30 seconds).
  - Drops after generation begins abort immediately; the adapter never retries mid-stream to avoid fragmented text output.
- **Fallback Parsing:** If the model emits XML tags or markdown tool calls instead of native JSON, `tool_parser.extract_xml_tools()` intercepts them before dispatch.

#### 3. Dynamic Tool Unwrapping (`tool_target.py`)

When the model invokes `call_tool(name="run_bash_command", arguments={...})`, `resolve_target()` unwraps the nested tool name. UI status indicators, telemetry counters, and Human-in-the-Loop gates evaluate the actual target action, not the generic proxy.

#### 4. Human-in-the-Loop Gating (`hitl.py`)

Tools that mutate state or run code (`run_bash_command`, `run_python_snippet`, `write_file`, MCP tools) pass through `ToolApprovalGate`:

- Generates a unified diff preview for file modifications via `generate_unified_diff()`.
- Suspends the loop and awaits user confirmation via the UI bridge.
- If rejected, returns `[TOOL SKIPPED]` directly to context.
- Pending decisions clean up inside `try/finally` blocks to prevent stranded locks.

#### 5. Tool Dispatch & Off-Ramp (`tool_dispatcher.py`)

- Delegated to `ToolDispatcher`: handles batch execution, HITL approval, error rendering, and wire-protocol persistence. `ToolDispatcher.citrine_model` maintains a cached copy of the active model; on runtime model switching, both `ReActAgent.citrine_model` and `ToolDispatcher.citrine_model` update together to keep UI widget titles consistent.
- Native Python tools execute in-process via `ToolRegistry.dispatch()`.
- If the model calls `final_answer`, the loop completes immediately, skipping any sibling tool calls in the same batch while recording matching `[TOOL SKIPPED]` events in declaration order.
- **One Resolver:** `response_parser.resolve_final_answer()` is the only place that turns a `final_answer` payload into the response. It picks the text from `content`, `answer`, `response`, or `text`, falls back to any streamed prose, strips leaked tool syntax, and extracts next steps. The empty-answer guard and `handle_final_answer()` both call it, so the text that gets validated is the text that gets delivered.
- **Empty `final_answer` Guard:** If the resolved text is empty (typically a reasoning model that thought at length, then called `final_answer({})`, or content that was only a `next_steps` block), the turn does not complete. The call returns a `[TOOL ERROR]` telling the model to put its reply in `content`, and the strand counter increments. Nothing blank reaches the UI or the session log.
- **Stored Once:** The delivered response lives only in the arguments of the `final_answer` call, which `SessionLog.record_final_answer()` rewrites to the cleaned text and extracted next steps. There is no separate trailing assistant message, so the model sees the answer once on every later request. Readers (TUI restore, copy-last, `turn.md`, FTS indexing, Web reload) get the text through `TurnEvent.display_text` or `SessionLog.last_response_text()`. Free text beside the call is commentary: it is kept only when it differs from the answer, and it is never the response.
- **Strand Reset:** Any successful tool result calls `TurnBudget.reset_strand()`. Only consecutive unproductive iterations count toward termination.
- Intermediate narration and tool errors return to the model inside `<tool_result>` tags.

#### 6. Loop & Stagnation Detection (`stagnation.py`)

`StagnationDetector` keeps a sliding window of the last 4 iterations. After each iteration it records the sequence of tool calls (name and arguments) plus the first 500 characters of each output, with digits stripped to tolerate changing timestamps or line numbers. Each time the sequence matches one already in the window, a repeat counter increments. Once it reaches `memory.repeat_intercept_threshold` (default 2, so the third identical iteration), the loop injects a high-priority `<system_notice>`: `STAGNANT LOOP DETECTED`. Detection resets after firing so a single false positive does not cascade.

#### 7. Stuck-Agent Recovery (`turn_recovery.py`)

- **Nudge Generation:** `turn_recovery.build_stuck_recovery_messages()` extracts thoughts, bounds context length using `truncate_output`, and generates `<system_notice>` nudges tailored to budget or pure-thought stalls.
- **Zero Output:** If the model yields no text and no tools, or only empty `final_answer` calls, and `stranded_count` exceeds 3 (i.e., after 4 or more stranded iterations), the turn terminates with an error notice. A successful tool call resets the counter.
- **Think Lobotomy:** If a reasoning model gets stuck looping inside its thought channel without executing actions, the engine sets `enable_thinking=False` on the subsequent turn to force immediate plain-text or tool generation. A rejected empty `final_answer` triggers this path too, because it raises `stranded_count`.

### Phase 3: Finalization

1. Commits turn event stream to `chat_history.json`.
2. Inserts turn text and artifacts into SQLite FTS5 for cross-session search.
3. **Interactive Next-Step Action Buttons:** When the model calls `final_answer(content=..., next_steps=[...])` (or if it emits next steps in prose), `response_parser.extract_suggested_next_steps_and_clean()` extracts them from the payload. Citrine presents these as clickable UI buttons in the TUI (`AgentMessage`) and Web (`nextSteps` event). Clicking a button immediately submits that action as the next prompt without manual typing.
4. Emits `TURN_END` to release UI inputs.

---

## Architectural Guardrails

- **Single Source of Truth:** `SessionLog.chat_history` is the sole authority for turns and events. `request_messages` is always derived on demand.
- **Budget Enforcements:** Soft limit at 15 tools injects a convergence notice; hard limit at 30 tools strips tools from the request, forcing immediate final answers.
- **Execution Modes:** Mode validation routes strictly through `src.core.commands.SUPPORTED_MODES` (`agent`, `chat`, `plan`), ensuring identical command and prompt behavior across TUI and Web.
- **Thread Safety:** The agent loop runs in a background worker thread. The TUI bridge (`src/tui/bridge.py`) turns every `AgentUIBridge` call into a typed Textual message via `post_message()`; the Web bridge feeds an `asyncio.Queue`. Agent code never touches widgets directly.
