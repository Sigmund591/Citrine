# The ReAct Loop

> Citrine's execution engine. Every user message that triggers reasoning, tool use, or generation flows through this loop.

## Overview

![Citrine ReAct Execution Loop](images/Citrine_ui_work_group.png)

The ReAct loop (`src/agents/agent_loop.py`) is a bounded, self-correcting execution engine that interleaves LLM reasoning with tool dispatch. It is *not* a simple "generate → call tool → repeat" loop. It is an opinionated system that actively manages its own context window, detects and breaks stagnant loops, recovers from stuck states, dynamically calculates token budgets, and enforces hard termination guarantees — all while streaming output to a live TUI or Web interface.

The loop is deliberately **model-agnostic**. It assumes nothing about the underlying model's intelligence. Every behavioral constraint that could be enforced architecturally *is* enforced architecturally, rather than being stuffed into the system prompt where it would tax the model's attention budget. This is the **"Less is More"** prompt philosophy in practice.

---

## Architecture

The ReAct system spans several core modules:

| File | Responsibility |
| --- | --- |
| [`agent_loop.py`](src/agents/agent_loop.py) | The `ReActAgent` class: turn setup delegation, the main loop, tool dispatch, budget enforcement, and stuck-agent recovery. |
| [`turn_bootstrap.py`](src/agents/turn_bootstrap.py) | `bootstrap_turn()`: turn directory creation, tool-unlock replay (`replay_tool_unlocks()`), dynamic environment anchor assembly (`<environment>`), pre-turn memory index rebuild, and system prompt assembly. |
| [`stagnation.py`](src/agents/stagnation.py) | `StagnationDetector`: sliding-window repeat-call loop detection using normalized string signatures with digit stripping. |
| [`interfaces.py`](src/agents/interfaces.py) | Defines `AgentUIBridge` protocol establishing the formal typing boundary between the agent and UI adapters (`UIBridgeMixin` for Textual TUI, `WebUIBridge` for FastAPI WebSockets). |
| [`session_log.py`](src/agents/session_log.py) | Owns typed turn events (`TurnEvent`), v1 session migration, and the LLM-compatible request projection pipeline (`to_request()`) without mutating stored history. |
| [`history.py`](src/agents/history.py) | Context hygiene: unified `manage_context_budget()` (two-phase hollowing with previews + structural trimming returning eviction summaries). |
| [`llm_utils.py`](src/utils/llm_utils.py) | Canonical `estimate_tokens()` function (all callers route here), plus `truncate_output()` / `truncate_head()`. |
| [`streaming.py`](src/agents/streaming.py) | `StreamHandler`: real-time streaming, panel kind state machine (`"thinking"`, `"agent"`, `"tool_call"`, `"hidden"`), and TTS routing. |
| [`tts_filter.py`](src/audio/tts_filter.py) | `TTSContentFilter`: code-fence-aware text filtering for spoken stream chunks. |
| [`tool_parser.py`](src/kernel/tool_parser.py) | `extract_xml_tools()`: self-healing multi-tier intercept for XML-wrapped tool calls, plus `sanitize_json_arguments()` for tool-call argument validation. |
| [`schemas.py`](src/core/schemas.py) | `KernelRequest` / `KernelResponse` / `TurnEvent`: validated data transfer objects for kernel communication and durable turn logging. |

### Dependency Flow

```text
User Message
    │
    ▼
execute_turn()          ◄── Delegates setup to bootstrap_turn()
    │
    ├──► bootstrap_turn()                 ◄── Turn dir creation, tool-unlock replay,
    │                                          environment anchor, pre-turn memory sync,
    │                                          system prompt assembly
    │
    ▼
run_loop()              ◄── The bounded ReAct loop (max N iterations)
    │
    ├──► SessionLog.to_request()          ◄── Typed-event projection, metadata stamping,
    │                                          auto-framing, and context budgeting
    │
    ├──► manage_context_budget()          ◄── Two-phase context window management (history.py)
    │
    ├──► StreamHandler.stream_response()  ◄── Streaming generation + UI panels (streaming.py)
    │       │
    │       └──► KernelAdapter.generate_stream()  ◄── LiteLLM transport (kernel_adapter.py)
    │
    ├──► extract_xml_tools()              ◄── Self-healing fallback for XML-wrapped tool calls
    │
    ├──► Tool dispatch (registry.dispatch)
    │
    ├──► Loop detection (StagnationDetector)
    │
    └──► Stuck-agent recovery (_handle_stuck_agent)
    │
    ▼
Post-turn finalization  ◄── Persists turn to session log/FTS, rebuilds memory index, emits TURN_END
```

---

## Turn Lifecycle

Every user message initiates a **turn**. A turn is the full lifecycle from user input to final agent response. Here is exactly what happens, in order:

### Phase 1: Turn Setup (`execute_turn` + `bootstrap_turn`)

`execute_turn` delegates all pre-loop setup to `bootstrap_turn()` ([`turn_bootstrap.py`](src/agents/turn_bootstrap.py)), which returns a `TurnSetup` dataclass (`turn_id`, `turn_dir`, `tool_results_dir`, `system_content`):

1. **Turn ID**: A UUID is generated. This is the primary key for telemetry, artifact paths, and session logs.

2. **Session Scoping & Context Directories**: A turn directory is created under `.citrine/sessions/{session_id}/turns/turn_{timestamp}_{turn_id}/` containing `tool_results/` and `Artifacts/` subdirectories. `execute_turn` assigns `str(setup.turn_dir / "Artifacts")` to `self.output_folder`. Tool results exceeding size thresholds are archived into the sibling `tool_results/` directory by `MemoryScribe.archive_if_large()`.

3. **Tool Scope Reset**: `replay_tool_unlocks()` clears previously discovered tools from `tool_registry`, then replays them from the `unlocked_tools` field on prior tool events in `session_log`. The field is populated from registry unlock events (drained after `load_skill`), ensuring untrusted tool output cannot forge unlock markers.

4. **Dynamic Environment Anchor**:
   `bootstrap_turn` constructs live environment context directly in memory and passes it to `PromptBuilder`:
   - `current_time`: Timestamp formatted using the configured timezone (`agent.timezone`, supporting `"local"`, `"utc"`, or IANA timezone strings).
   - `time_since_last_activity`: Computed via `_humanize_idle_gap` to surface tokenless elapsed wall-clock time (e.g. "4 hours") between user turns (addressing model time blindness; arXiv:2506.05790). Measured strictly against naive local time to prevent phantom UTC offset gaps.
   - `context_tokens_used`, `context_window_limit`, `context_utilization_pct`: Estimated token count and percentage of the context window consumed.
   - `active_backend`, `active_model`: Active kernel backend and model name.
   - `unlocked_skills`: Sorted list of unlocked skills currently active in the registry.
   - `git_branch`, `git_dirty_files_count`: Git working directory status anchor.

5. **Memory Consolidation Sync**:
   `scribe.rebuild_index()` runs asynchronously in a worker thread before prompt construction, guaranteeing that any external edits to files in `.citrine/memory/` are immediately indexed into `MEMORY.md`.

6. **System Prompt Assembly**:
   `prompt_builder.build_master_index_prompt()` constructs the system message from disk on demand:
   - `identity.md` with `[session_id]` interpolation.
   - Optional required context files.
   - Mode-gated success criteria loaded from `os_prompts_config.yaml` (`success_criteria` for agent/plan, `success_criteria_chat` for chat), falling back to hardcoded constants that preserve the `final_answer` terminal contract.
   - Volatile context: `FILE_TREE.md` (excluded in chat mode), `MEMORY.md`, and `USER.md`.
   - Dynamic environment: In-memory runtime telemetry wrapped in `<environment>` XML tags.
   - Mode block: `<mode>` XML block for `chat` or `plan` modes.

7. **Raw Logging & Telemetry**:
   `scribe.log_raw_request()` appends the user's goal to `session_raw.log` with a timestamp header, and `telemetry.emit("TURN_START")` fires.

### Phase 2: The Loop (`run_loop`)

`run_loop` receives the fully-assembled `system_content` from `bootstrap_turn`. It manages execution across up to `turn_max_iterations` iterations (default: 20):

- Budget state is tracked by a single `TurnBudget` instance encapsulating soft limit (`turn_tool_budget`, default 15), hard limit (`turn_hard_tool_budget`, default 30 / 2× soft), max iterations, tools used, and stranded count.
- In `/chat` mode, the `KernelRequest` `tools` field is architecturally restricted to `_CHAT_MODE_TOOLS: frozenset({"final_answer", "web_search"})` on every iteration.
- Execution-gated tools (`_GATED_TOOLS: frozenset({"run_bash_command", "run_python_snippet"})`) require interactive human confirmation before dispatch.
- Reasoning tools (`_BUDGET_EXEMPT_TOOLS: frozenset({"update_working_memory", "plan"})`) bypass tool budget consumption.
- A `StagnationDetector` instance tracks repeat-call loop detection over a sliding window for the turn's lifetime.
- The UI initializes the turn's work group via `ui.prepare_turn(turn_number=0)`.

### Phase 3: Finalization

In the `finally` block of `execute_turn`:

1. `scribe.write_turn(setup.turn_dir, setup.turn_id, user_goal, session_log)` writes the turn transcript and logs history to SQLite FTS5 table `turns_fts`.
2. `scribe.rebuild_index()` runs asynchronously to refresh `MEMORY.md` with any domain notes or concepts created during the turn.
3. `telemetry.emit("TURN_END")` closes the turn instrumentation span.

---

## The Main Loop — Iteration by Iteration

Each iteration of `run_loop` follows this sequence:

### 1. Working Memory Re-read & Message Projection (`SessionLog.to_request`)

Before every LLM call, `run_loop` checks the active session directory for `working_memory.md`. If present and non-empty, it appends `\n\n<working_memory>\n{wm_text}\n</working_memory>` to `system_content`.

Then `SessionLog.to_request()` builds a fresh request payload from durable `TurnEvent` records through an ordered pipeline without mutating underlying history:

1. **Schema Projection**: Converts `TurnEvent` items to LiteLLM message dicts with transient tags (`_kind`, `_turn`, `_elapsed_ms`).
2. **System Message Insertion**: Inserts `system_content` (including `<working_memory>`) at index 0 *before* context budgeting so that its token footprint is counted against the budget.
3. **Context Budget Pass (`manage_context_budget`)**:
   Runs a single-pass context manager in `src/agents/history.py`:
   - Calculates available budget: `max(4000, context_window - max(1500, reserve_tokens))`, where `reserve_tokens` defaults to `max_output_tokens` (preventing prompt starvation for large generation budgets).
   - If under budget, returns immediately.
   - **Phase 1: Hollow old tool results**:
     - Scans tool results that pre-date the most recent assistant message.
     - Replaces their content with an informative stub built by `_build_hollow_stub()`:
       `[Cleared | {tool_name} | {line_count} lines | {status} | "{preview}"]`
       where `status` is `"OK"` or `"Error"` and `preview` is the first non-XML content line up to 120 characters.
     - For `load_skill`, stubs to `[Playbook Cleared]`.
     - *Key invariant*: Preserves message structure (`role: "tool"`, `name`, `tool_call_id`) to prevent orphan tool-call 400 errors from OpenAI-compatible backends.
   - **Phase 2: Drop oldest messages & build `<evicted_history>` ledger**:
     - If still over budget after Phase 1, drops messages oldest-first from the front.
     - Always preserves two pinned anchors: the system message (index 0) and the original user goal (first user message).
     - *Bidirectional Atomic Tool/Assistant Group Eviction Invariant*: To strictly maintain OpenAI wire protocol rules (where every `tool_call` declared on an assistant message must have a corresponding `role: "tool"` response), dropping an assistant message with `tool_calls` automatically evicts all of its child `tool` messages atomically—regardless of message position or interleaved `<system_notice>` entries. Conversely, if a `tool` message is selected for eviction, its parent assistant message and all sibling `tool` messages are evicted together as an indivisible unit. This prevents orphaned tool responses or dangling call IDs from triggering 400 Bad Request errors.
     - Returns 1-line eviction summaries (`_eviction_summary`) for dropped messages (e.g. `[Assistant called: read_file, grep]`, `[User: "inspect logs"]`).
     - `to_request()` injects up to 15 of these summaries inside `<system_notice><evicted_history>...</evicted_history></system_notice>` right after the system message, allowing the model to retain awareness of evicted discussion.
4. **Metadata Stamping**: Wraps tool content in `<tool_result>` tags and prepends `<execution_metrics elapsed_ms="..." turn="..." />` if elapsed time or turn numbers exist.
5. **Auto-Framing Large Payloads**: User messages exceeding `payload_token_threshold` (default 2000 tokens) are wrapped in `<context_document>` tags accompanied by an instructional notice directing the model to analyze the document.
6. **Cleanup**: Strips internal pipeline keys (`_tokens`, `_kind`) before returning the message list.

### 2. Budget & Convergence Checks (`_prepare_iteration_messages`)

Before generating, the loop checks budget limits:

- **Soft Budget Warning (Convergence)**: When `budget.soft_exhausted` is reached (`tools_used >= soft_limit`, default 15), if not previously warned, a notice is injected:

  ```xml
  <system_notice>
  You have used {tools_used} of ~{soft_limit} expected tools; begin converging.
  </system_notice>
  ```

- **Hard Budget Cutoff (Termination Guarantee)**: When `budget.is_exhausted(iteration)` is reached (`iteration >= max_iterations - 1` or `tools_used >= hard_limit`, default 30):
  - Injects terminal notice:

    ```xml
    <system_notice>
    ABSOLUTE TOOL BUDGET OR MAX ITERATIONS REACHED. You may NOT call any more tools. Respond to the user NOW using ONLY the information you have already gathered.
    </system_notice>
    ```

  - `tools` is set to `None` in the `KernelRequest`, structurally preventing further tool calls.
  - `enable_thinking` is forced to `False` so the final answer cannot be buried inside an unparsed reasoning block.
  - UI status updates to "Finalizing".

### 3. Streaming Generation (`StreamHandler.stream_response`)

The `KernelRequest` is passed to `StreamHandler.stream_response()`:

1. Opens a streaming connection via `KernelAdapter.generate_stream()`.
2. LiteLLM yields deltas with `reasoning_content` / `thinking` / `reasoning` as `("thinking", chunk)` or content as `("agent", chunk)`.
3. Reconstructs `<think>` and `</think>` tags strictly for the raw log buffer (`session_raw.log`).
4. Manages sequential UI panels, closing the active panel before opening a new one:
   - `"thinking"`: Dim "Thinking" panel.
   - `"agent"`: Cyan model-name panel.
   - `"tool_call"`: Yellow "Preparing Tool" panel with markdown JSON block.
   - `"hidden"`: Status bar update only ("Formatting Tool Call...").
5. Buffers and flushes text to the UI at configurable intervals (`stream_flush_ms`, default 150ms).
6. Routes agent text through `TTSContentFilter` (`src/audio/tts_filter.py`), replacing markdown code fences with "Code snippet provided." before speaking.
7. Reports live token generation rate (`tps`) every `stream_telemetry_interval` chunks.
8. Returns: `(raw_text, telemetry_dict, tool_calls, thinking_text, clean_text)`.

#### Self-Healing XML Tool Interceptor (`tool_parser.extract_xml_tools`)

After streaming completes, the agent loop calls `extract_xml_tools()` to catch tool calls emitted as XML tags rather than native function calling JSON. It inspects both `clean_text` and `thinking_text`:

- **Multiline Blockquote Shield**: Pre-filters tool patterns occurring inside markdown blockquotes (`> ...`), traversing backwards across continuous lines to the previous blank line to prevent executing quoted tool snippets or discussion of untrusted payloads.
- **Code Block Shield**: Generic tool execution (`tool_call`, `tool_code`, `invoke`, `action`, etc.) within fenced markdown code blocks is strictly shielded against secondary prompt injection from code blocks or documentation examples. Only `final_answer` is permitted within markdown fences (accommodating reasoning models emitting terminal deliverables in code blocks).
- **Tier 1 (Wrapper JSON)**: Wrapper tags (`<tool_call>`, `<tool_code>`, `<invoke>`, `<call>`, `<action>`, `<function_call>`) enclosing JSON or flattened action JSON (`{"action": ...}`).
- **Tier 2 (Hermes/Mythos)**: `<function=name><parameter=key>value</parameter></function>`.
- **Tier 3 (Generic XML)**: Nested XML child elements parsed via `xml.etree.ElementTree` (`<name>`, `<arguments>`, `<parameters>`).

Recognized tool calls are normalized into standard LiteLLM tool call format, and their XML tags are excised from visible agent text. All extraction patterns (`_RE_TOOL_PATTERN`, `_RE_FENCE_BLOCK`, `_RE_HERMES_FUNCTION`, `_RE_HERMES_PARAM`) are pre-compiled at module load to avoid regex compilation overhead during streaming and response parsing.

### 4. Tool Dispatch (`_dispatch_tool_calls` & `_execute_single_tool_call`)

When tool calls are returned and the hard budget is not blown:

1. **Sanitization & Single Deserialization**: `sanitize_json_arguments()` is the single deserialization point for tool arguments. It validates parseable JSON and attaches the parsed dictionary as `_parsed_arguments` on each tool call for all downstream consumers (`_resolve_target`, HITL approval, and `registry.dispatch`). When appending to `session_log`, internal markers (`_`-prefixed keys) are stripped off so the persisted wire format replayed to LiteLLM remains clean. Malformed JSON is marked with `_citrine_error` and replaced with `"{}"` to produce a visible error terminal rather than crashing LiteLLM.

2. **`final_answer` handling & Trailing Skipped Call Sequencing**:
   - The primary and expected path for turn completion.
   - Parses `final_text` and optional `next_steps` list from arguments.
   - **Wire Protocol Sequencing Invariant**: To strictly comply with OpenAI wire specifications, all declared tool calls in the batch must have corresponding `role: "tool"` responses before any subsequent assistant messages or turns:
     1. Appends the tool event for `final_answer` itself (`"Final answer delivered to the user."`).
     2. Appends `[TOOL SKIPPED] Execution aborted because final_answer concluded the turn.` for any trailing tool calls in the declared batch, strictly preserving declaration order and emitting telemetry with `status="skipped"`.
     3. Appends the assistant message (`final_text`) to `session_log`. The reasoning trace (`thinking`) is captured strictly on the assistant turn initiating the `final_answer` tool call (or synthetic dispatch), preventing duplicate thought entries in `chat_history.json`.
   - Renders the response cleanly in the UI via `self.ui.present_turn_response(final_text, title=self.citrine_model, next_steps=next_steps)`.
   - Speaks `final_text` via TTS if enabled.
   - Loop breaks cleanly.

3. **Mid-Batch Stubs & Interruption Safeguards**:
   - If the hard budget is reached mid-batch, subsequent tool calls append:
     `[TOOL ERROR] Absolute tool budget exceeded. Call aborted.`
   - **Batch Dispatch `finally` Guarantee**: The entire tool batch dispatch loop is wrapped in a `try...finally` block tracking `executed_call_ids`. If execution aborts prematurely due to an unexpected exception, task cancellation, or unhandled runtime failure, the `finally` block guarantees that every declared tool call in the batch receives a synthetic `[TOOL ERROR] Execution aborted before completion.` response. This prevents malformed conversation logs where an assistant `tool_calls` message has unmatched tool responses.

4. **Single Tool Execution**:
   - Resolves target string via `_resolve_target(args, tool_name)` using the pre-parsed arguments (formats readable targets for `grep`, `read_file` line slices, `list_past_sessions`, profile facts, `run_python_snippet` first line, etc.).
   - UI mounts a streaming terminal widget prior to execution: `self.ui.create_streaming_terminal(call_id, tool_name, target)`.
   - **Approval Gate (Human-in-the-Loop)**: Checked via `_is_gated_tool(tool_name)`:
     - Shell & script execution: `_GATED_TOOLS: frozenset({"run_bash_command", "run_python_snippet"})`.
     - File edit operations: `_FILE_EDIT_TOOLS: frozenset({"multi_edit", "write_file"})`, active when `agent.gate_file_edits` is `true` (default).
     - External MCP tools: active when `agent.gate_mcp_tools` is `true` (default).
     - If gated, execution suspends pending explicit user confirmation via the `AgentUIBridge` protocol:
       1. Uses pre-parsed arguments dict (`args`).
       2. For file edit tools, calls `file_ops.preview_file_operation(tool_name, args)` to generate a simulated unified diff (`diff_preview`) or simulation error before touching disk.
       3. Calls `self.ui.request_tool_approval(call_id, tool_name, target, args, diff=diff_preview)` to surface the interactive approval card and sets status to `"Awaiting approval: <tool_name>"`.
       4. `await self.ui.wait_for_approval(call_id)` asynchronously blocks the loop until the user responds.
       5. On **reject**: streams `[TOOL SKIPPED] User rejected execution.` to terminal, marks tool call status as `"error"`, emits telemetry with `status="rejected"`, and records the skipped stub in `session_log` (preserving the OpenAI tool-call/tool-response pairing invariant without executing the tool). The gate enforces fail-secure semantics: any decision other than `"approve"` is treated as a rejection.
       6. On **approve**: resets status to `"Executing <tool_name>"` and resumes execution into `tool_registry.dispatch()`.
     - *Bridge Behavior*: The TUI adapter (`UIBridgeMixin`) auto-approves all gates, whereas the Web adapter (`WebUIBridge`) blocks on an `asyncio.Event` until a client WebSocket message (`approval_response`) resolves it.
     - *Web UI Integration*: The frontend unifies the approval review and tool execution terminal into a single, cohesive card per tool call with dynamic status indicators (`⚡ Pending`, `⚙ Running`, `✓ Approved/Success`, `✗ Rejected/Error`), diff metrics (`+N -M`), and expandable drawer tabs (Diff & Output).
   - `tool_registry.dispatch(tool_name, args)` executes the tool (sync or async) with the pre-parsed arguments dict (or deserialized string if called externally).
   - Records signature in `stagnation.record_call()`.
   - Increments `budget.use_tool()` (reasoning tools in `_BUDGET_EXEMPT_TOOLS` like `update_working_memory` and `plan` are exempt).
   - Drains runtime unlocked skills via `tool_registry.drain_unlock_events()`.
   - Outputs tool result to the streaming terminal and updates the UI tool budget counter.
   - Large output archival: `scribe.archive_if_large()` checks if output length exceeds `max_tool_result_chars` (default 12000). Oversized results are saved to `.citrine/sessions/{session_id}/turns/{turn_id}/tool_results/tool_out_{tool}_{uuid}.txt` and truncated with a pointer notice.
   - Appends typed `tool` event to `session_log`.

5. **Loop Detection**:
   - If not `final_answer` or budget-blown, calls `stagnation.check_iteration()`. If stagnant, injects a warning notice.

6. **Error Notice Injection**:
   - If any tool returned an error (`[TOOL ERROR]` or `[ERROR]`), injects:

     ```bash
     TOOL EXECUTION FAILED. One or more tools returned an error. Think carefully about WHY it failed. If it was a simple typo or syntax error, correct your arguments and try again. If the tool is the wrong approach entirely, attempt a different strategy.
     ```

### 5. Loop Detection (`StagnationDetector` in `stagnation.py`)

A per-turn `StagnationDetector` compares tool calls across iterations to prevent models from repeating identical failing or unproductive commands:

- Call signature:
  `sig = f"{tool_name}|{orjson.dumps(args, option=orjson.OPT_SORT_KEYS, default=str).decode()}"`
  `normalized_result = re.sub(r"\d+", "", result)[:500]`
  `signature = f"{sig}|{normalized_result}"`
  *(Digits in the first 500 characters of the result are stripped so that line numbers, timestamps, or counters do not disguise identical loop outcomes.)*
- Tracks signature sets across a C-level circular ring buffer (`collections.deque(maxlen=window_size)`) of 4 iterations (`window_size = 4`) with $O(1)$ auto-eviction.
- If an identical signature set repeats consecutively $\ge$ `repeat_intercept_threshold` (default 2), a `<system_notice>` is injected:

  ```bash
  STAGNANT LOOP DETECTED: You executed the exact same sequence of tools {N+1} times consecutively, and the outputs were IDENTICAL every time...
  ```

  The counter resets after injection to allow course correction.

### 6. Stuck-Agent Recovery & Think Lobotomy

If the model produces no tool calls and no visible text, or exceeds budget without outputting text:

1. **Stranded Counter**: Increments `budget.stranded_count`. After 3 consecutive stranded iterations, the loop force-terminates to protect against infinite loops.

2. **Recovery Message Assembly (`_handle_stuck_agent`)**:
   - Truncates thinking or clean text to `max_thinking_chars` (default 8000) using `truncate_output()`.
   - If pure thought: prepends `[Internal Thought Process — the user has NOT seen this]`.
   - Preserves the assistant message as plain text to maintain valid conversation structure.
   - Injects recovery notice:
     - **Budget failure**: Demands immediate text response; calls `budget.force_exhaust()`.
     - **Thought failure**: Nudges model to deliver its composed thought via `final_answer` or call a tool.

3. **Think Lobotomy**:
   On the recovery iteration following a budget failure or stranded pure-thought turn, `enable_thinking` is set to `False` in `KernelRequest`. This forcibly strips the think channel, preventing small reasoning models from getting stranded in endless apologies inside `<think>` tags.

### 7. Normal Termination

- **Primary Path**: Model successfully calls the `final_answer` tool.
- **Secondary Fallback**: Model outputs plain text with no tool calls and no stuck conditions (e.g. forced response after budget exhaustion). The text is presented via `ui.present_turn_response()`, appended to `session_log`, and the loop terminates.

---

## Context Hygiene Pipeline

Context window management is strictly two-phase and zero-loss:

| Layer | Mechanism | When |
| --- | --- | --- |
| **Layer 1: Output Truncation** | `MemoryScribe.archive_if_large()` | Proactively during tool dispatch before result enters `session_log`. Saves full output to `tool_results/` and returns compact excerpt. |
| **Layer 2: Context Budgeting** | `manage_context_budget()` in `history.py` | Before generation during `SessionLog.to_request()`. Phase 1 hollows old tool results with informative stubs; Phase 2 drops oldest messages and compiles `<evicted_history>` ledger. |

All per-message token estimations strictly route through canonical `src/utils/llm_utils.estimate_tokens()`, which uses a pre-compiled translation deletion table (`str.translate`) for zero-overhead C-speed execution.

---

## The Budget System

| Concept | Value | Purpose |
| --- | --- | --- |
| `turn_tool_budget` | `15` (default) | UI-facing soft limit. Triggers convergence warning when reached. |
| `turn_hard_tool_budget` | `30` (default: 2× soft) | Structural cutoff. Tools removed from request and think channel disabled. |
| `turn_max_iterations` | `20` (default) | Maximum LLM round-trips per turn. Independent safety valve. |

---

## Streaming & Threading Architecture

### Threading Model

- **Textual TUI**: `run_loop` executes inside a Textual `@work(thread=True)` OS worker thread. UI updates route through `UIBridgeMixin` as strongly typed messages (`StreamChunk`, `TurnResponse`, `PrepareTurn`, etc.) via non-blocking `post_message()`. Module state (such as `ToolExecutor` context variables and tool registry) is shared directly.
- **Web UI**: Turns execute inside native `asyncio.Task` coroutines where `WebUIBridge` non-blockingly pushes serialized events into an `asyncio.Queue` consumed by WebSocket handlers without thread marshaling.

### Panel Lifecycle

1. `StreamHandler` monitors stream kind transitions (`"thinking"`, `"agent"`, `"tool_call"`, `"hidden"`).
2. On kind change, pending buffered text is flushed, the existing panel is finalized via `ui.stream_finalize()`, and a new panel begins (`ui.stream_begin()`).
3. Leading whitespace in `"agent"` chunks is absorbed into the preceding panel to prevent visual flashing.
4. Tool call JSON chunks are classified as `"hidden"` or `"tool_call"`, displaying "Formatting Tool Call..." on the status line without breaking UI panels.

---

## Configuration Reference

For all ReAct loop tunables, please see the unified **[Configuration Guide](CONFIG.md)**. Key agent loop parameters in `.citrine/config.default.yaml`:

- `agent.turn_tool_budget`: Soft tool limit (default 15).
- `agent.turn_hard_tool_budget`: Hard tool limit (default 30 / 2× soft).
- `agent.turn_max_iterations`: Maximum loop round-trips per turn (default 20).
- `agent.max_thinking_chars`: Max chars of thinking preserved on stuck recovery (default 8000).
- `agent.max_tool_result_chars`: Base cap on tool output before disk archival (default 12000).
- `agent.stream_flush_ms`: UI streaming flush interval in ms (default 150).
- `agent.stream_telemetry_interval`: Token rate recalculation frequency (default 10 chunks).
- `agent.payload_token_threshold`: Document payload auto-framing threshold (default 2000 tokens).
- `agent.gap_annotation_threshold_seconds`: Idle gap threshold for time-blindness annotation (default 900s).
- `agent.timezone`: System timezone for agent timestamps (default `"local"`).
- `memory.repeat_intercept_threshold`: Consecutive identical tool-call sequences before stagnation triggers (default 2).

---

## Crash Recovery

If an unhandled exception occurs in `run_loop`:

1. `self.ui.end_work_group()` safely collapses any open UI work group.
2. The error is displayed in the UI via `self.ui.error()`.
3. Telemetry emits `AGENT_LOOP_ERROR`.
4. In `execute_turn`'s `finally` block, `scribe.write_turn()` persists whatever history was accumulated, ensuring conversation state is never lost.

The loop **never crashes the TUI or Web session**. All exceptions are contained at the loop boundary.

---

## Design Decisions & Rationale

### Why `final_answer` exists

The `final_answer` tool exists because models frequently struggle with "just stop and talk," especially when reasoning paths lead them to:

- Trail off mid-thought without committing to a response
- Output raw JSON or XML instead of natural language
- Get stuck inside `<think>` channels and never emit standard markdown

The explicit JSON schema of `final_answer` acts as a structural "format attractor" that reliably pulls small reasoning models out of their think channel and enforces a clean delivery contract.

### Why two-tier budgets

A single hard budget creates a cliff: the model is happily calling tools, then suddenly can't. The two-tier system lets the UI show "budget: -3" and injects a soft convergence notice (`"begin converging"`) before the structural lockout kicks in, giving the model softer pressure to wrap up gracefully.

### Why signature-based loop detection with digit stripping

Name-only detection would flag legitimate retry patterns (e.g., reading a file after editing it). By comparing both normalized arguments and output results (with digits stripped from the first 500 characters), we only flag truly stagnant loops where the model is executing identical commands without state change, while preventing fluctuating timestamps, line numbers, or memory addresses from masking the repetition.

### Why tool results are wrapped in `<tool_result>` tags

XML-style wrapping gives the model a clear structural boundary for tool output. Without it, models frequently confuse tool output with their own prior text, especially when tool results contain natural language or code. Static `<tool_result>` tags improve model pattern recognition across iterations.

### Why `<system_notice>` under `role: "user"` instead of system messages

System messages have different attention characteristics depending on the model. Some models treat system messages as lower priority than user messages. By injecting notices as `role: "user"` with `<system_notice>` XML tags, we ensure they receive high attention weight while remaining visually and structurally distinct in the conversation log.
