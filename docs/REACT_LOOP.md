# The ReAct Loop

> Citrine's execution engine. Every user message that triggers reasoning, tool use, or generation flows through this loop.

## Overview

![Citrine ReAct Execution Loop](images/Citrine_ui_work_group.png)

The ReAct loop (`src/agents/agent_loop.py`) is a bounded, self-correcting execution engine that interleaves LLM reasoning with tool dispatch. It is *not* a simple "generate → call tool → repeat" loop. It is an opinionated system that actively manages its own context window, detects and breaks stagnant loops, recovers from stuck states, dynamically calculates token budgets, and enforces hard termination guarantees — all while streaming output to a live TUI.

The loop is deliberately **model-agnostic**. It assumes nothing about the underlying model's intelligence. Every behavioral constraint that could be enforced architecturally *is* enforced architecturally, rather than being stuffed into the system prompt where it would tax the model's attention budget. This is the **"Less is More"** prompt philosophy in practice.

---

## Architecture

The ReAct system spans several files:

| File | Responsibility |
| --- | --- |
| [`agent_loop.py`](src/agents/agent_loop.py) | The `ReActAgent` class: turn setup delegation, the main loop, tool dispatch, budget enforcement, stuck-agent recovery. Uses `DispatchResult` / `TurnContext` dataclasses for structured state flow. |
| [`turn_bootstrap.py`](src/agents/turn_bootstrap.py) | `bootstrap_turn()`: turn directory creation, tool-unlock replay (`replay_tool_unlocks()`), system prompt assembly, and semantic auto-injection — everything `execute_turn` needs before the loop can start. |
| [`stagnation.py`](src/agents/stagnation.py) | `StagnationDetector`: signature-hash based repeat-call loop detection, one stateful instance per turn. |
| [`interfaces.py`](src/agents/interfaces.py) | Defines `AgentUIBridge` protocol establishing the formal typing boundary between the agent and the TUI |
| [`session_log.py`](src/agents/session_log.py) | Owns typed turn events, v1 session migration, and projection into an LLM-compatible request without mutating stored history. |
| [`history.py`](src/agents/history.py) | Context hygiene: unified `manage_context_budget()` (two-phase hollowing + trimming), history append |
| [`llm_utils.py`](src/core/llm_utils.py) | Canonical `estimate_tokens()` function (all callers route here), plus `truncate_output()` / `truncate_head()` |
| [`streaming.py`](src/agents/streaming.py) | `StreamHandler`: real-time streaming, thinking/agent panel management, TTS routing |
| [`stream_filters.py`](src/agents/stream_filters.py) | `TTSContentFilter` (code-fence-aware TTS text filtering) and `ThinkTagAbsorber` (inline `<think>` tag reclassification), both stateful per-stream. |
| [`tool_parser.py`](src/kernel/tool_parser.py) | Regex-based XML tool-call extraction from raw text output, plus `sanitize_json_arguments()` for tool-call argument validation. |
| [`session_summarizer.py`](src/agents/session_summarizer.py) | `summarize_session()`: the exit-time LLM summarization pipeline used by `main.py`. |
| [`schemas.py`](src/core/schemas.py) | `KernelRequest` / `KernelResponse`: Pydantic-validated payloads for all LLM communication |

### Dependency Flow

```text
User Message
    │
    ▼
execute_turn()          ◄── Delegates setup to bootstrap_turn()
    │
    ├──► bootstrap_turn()                 ◄── Turn dir creation, tool-unlock replay,
    │                                          system prompt assembly, semantic injection
    │
    ▼
run_loop()              ◄── The bounded ReAct loop (max N iterations)
    │
   ├──► SessionLog.to_request()           ◄── Typed-event projection, framing, metadata, and context budgeting
    │
    ├──► manage_context_budget()          ◄── Two-phase context window management (history.py)
    │
    ├──► StreamHandler.stream_response() ◄── Streaming generation + UI panels (streaming.py)
    │       │
    │       └──► KernelAdapter.generate_stream()  ◄── LiteLLM transport (kernel_adapter.py)
    │
    ├──► Tool dispatch (registry.dispatch)
    │
    ├──► Loop detection (StagnationDetector)
    │
    └──► Stuck-agent recovery (_handle_stuck_agent)
```

---

## Turn Lifecycle

Every user message initiates a **turn**. A turn is the full lifecycle from user input to final agent response. Here is exactly what happens, in order:

### Phase 1: Turn Setup (`execute_turn` + `bootstrap_turn`)

`execute_turn` delegates all pre-loop setup to `bootstrap_turn()` ([`turn_bootstrap.py`](src/agents/turn_bootstrap.py)), which returns a `TurnSetup` (turn_id, turn_dir, tool_results_dir, system_content, injected_memory). Here is exactly what happens, in order:

1. **Turn ID**: A UUID is generated. This is the primary key for telemetry, artifact paths, and session logs.

2. **Session Scoping**: A turn directory is created under `.citrine/sessions/{session_id}/turns/{turn_id}/`. The turn's `tool_results` subdirectory path is returned as part of `TurnSetup` and assigned to `self.output_folder` in `execute_turn`, routing tool result archival to the correct turn directory.

3. **Tool Scope Reset**: `replay_tool_unlocks()` clears previously discovered tools, then replays them from the `unlocked_tools` field on prior tool events. The field is populated from registry unlock events, rather than text in a tool result, so untrusted output cannot grant capabilities by forging a marker.

4. **Raw Logging**: The user's goal is appended to `session_raw.log` with a timestamp header.

5. **System Prompt Assembly**: `prompt_builder.build_master_index_prompt()` constructs the system message from context files (`identity.md`, `FILE_TREE.md`, `MEMORY.md`, etc.). The active execution mode (set via `/agent`, `/plan`, or `/chat` slash command) is passed here and gates what gets included:

   | Component | Agent | Plan | Chat |
   | :--- | :---: | :---: | :---: |
   | `identity.md` | ✓ | ✓ | ✓ |
   | `AGENTS.md` | ✓ | ✓ | — |
   | `<success_criteria>` / `<failure_conditions>` | ✓ (full) | ✓ (full) | ✓ (minimal) |
   | `FILE_TREE.md` | ✓ | ✓ | — |
   | `MEMORY.md` / `USER.md` | ✓ | ✓ | ✓ |
   | Scratchpad notice + `<active_scratchpad>` | ✓ | ✓ | — |
   | `<mode>` block (`mode_chat.md` / `mode_plan.md`) | — | ✓ | ✓ |

   All of these prompt fragments live under `.citrine/prompts/` (see [Prompt Architecture](PROMPT_ARCHITECTURE.md)) and are optional except `<success_criteria>`, which falls back to a hard-coded default if its file is missing — the `final_answer` terminal-contract instruction must always reach the model.

6. **Semantic Auto-Injection (Level 3 Memory)**: If the user's message is longer than 5 characters and a `SemanticSearchManager` is available:
   - The top-K most relevant memory chunks are retrieved.
   - These are injected into the system prompt inside `<semantic_memory_injection>` tags.
   - This is invisible to the user and happens on every turn.

### Phase 2: The Loop (`run_loop`)

`run_loop` receives the fully-assembled `system_content` from `bootstrap_turn` and does not append any further prompt content itself — it only runs the ReAct loop. `SessionLog.to_request()` builds the initial request payload from durable turn events.

The loop runs for up to `turn_max_iterations` iterations (default: 20). In `/chat` mode, the `KernelRequest` `tools` field is restricted to `{final_answer, web_search, read_urls}` on every iteration regardless of budget state — this is enforced architecturally, not via prompt text. Budget state is tracked by a single `TurnBudget` object, which encapsulates soft limit, hard limit (2× soft), max iterations, tools_used, and stranded_count. A `StagnationDetector` instance (see below) tracks repeat-call loop detection for the turn's lifetime.

### Phase 3: Finalization

After the loop exits (by any path), `scribe.write_turn()` persists the full turn data and `telemetry.emit("TURN_END")` closes instrumentation.

---

## The Main Loop — Iteration by Iteration

Each iteration of `run_loop` follows this sequence:

### 1. Context Hygiene

Before every LLM call, a single context budget manager runs: `manage_context_budget(request_messages, context_window)`.

This function performs two phases in a single pass:

**Phase 1: Hollow old tool results** — Selective content eviction.

- Calculates the budget as `max(4000, context_window - 1500)` tokens.
- If under budget, returns immediately (no-op).
- If over: replaces the *content* of old tool-result messages (only those *before* the most recent assistant message) with a short stub: `"Result cleared to save context space."`.
- Special case: `load_skill` results get a different stub preserving the fact that tools were unlocked.
- Token savings are tracked incrementally — no O(n²) recounting.
- Stops evicting as soon as the total drops below budget.
- **Key design choice**: The message *structure* (role, name, tool_call_id) is preserved. The LLM still knows a tool was called and succeeded — it just can't see the output anymore. This prevents the "orphan tool_call" 400 errors that plague naive trimming approaches.

**Phase 2: Drop oldest messages** — Hard structural trim.

- If *still* over budget after Phase 1, removes messages from the front of the list.
- Two anchor messages are always preserved: the system message (index 0) and the first user message (the original task).
- All other messages are dropped oldest-first until the budget is satisfied.
- No external dependencies — replaces the former `litellm.utils.trim_messages` call.

### 2. Budget Exhaustion Check

Before generating, the loop checks if this is a terminal iteration:

```python
budget_exhausted = (
    iteration == active_max_iterations - 1
    or tools_used >= active_tool_budget * 2
)
```

> [!IMPORTANT]
> The tool budget has two tiers:
>
> - **Soft budget** (`turn_tool_budget`, default 15): The number shown to the user in the UI. Informational.
> - **Hard budget** (`turn_tool_budget * 2`, i.e. 30): The actual cutoff. Once this many tools have been dispatched, tools are removed from the request entirely and the model is forced to finalize.

If the budget is exhausted:

- A `<system_notice>` is injected telling the model it may NOT call tools.
- The `tools` parameter is set to `None` in the `KernelRequest`, structurally preventing tool calls.

### 3. Streaming Generation

The `KernelRequest` is constructed and passed to `StreamHandler.stream_response()`, which:

1. Opens a streaming connection via `KernelAdapter.generate_stream()`.
2. Classifies each chunk as `"thinking"`, `"agent"`, or `"hidden"` (tool call JSON).
3. Manages sequential UI panels — finalizing each panel before opening the next (e.g., a thinking panel closes before an agent panel opens).
4. Buffers and flushes text to the UI at configurable intervals (`stream_flush_ms`).
5. Routes agent text to TTS (skipping code blocks).
6. Reports live token-rate telemetry every N chunks.
7. Returns: `(raw_text, telemetry_dict, tool_calls, thinking_text, clean_text)`.

#### The Self-Healing XML Interceptor

After streaming completes, the agent loop calls `extract_xml_tools` from `tool_parser.py`, which runs a regex-based interceptor that catches tool calls emitted as XML tags (Hermes-style) rather than native function calling. This handles models like Qwen that sometimes emit:

```xml
<tool_call>
{"name": "read_file", "arguments": {"path": "src/main.py"}}
</tool_call>
```

The interceptor supports four formats:

1. JSON payload inside wrapper tags (`<tool_call>`, `<function_call>`, `<invoke>`, etc.)
2. Hermes/Mythos format: `<function=name><parameter=key>value</parameter></function>`
3. Standard XML with `<name>` and `<arguments>` child elements
4. Direct tool-tag format: `<tool_name arg="val">content</tool_name>`

Code blocks (`` ``` `` and `` ` ``) are explicitly excluded to prevent executing tool calls that the model is merely *discussing* in markdown.

### 4. Tool Dispatch

If the model returned tool calls and the budget isn't blown:

1. **Sanitization**: Every tool call's `arguments` field is validated as parseable JSON. If it's malformed, it's replaced with `"{}"` to prevent LiteLLM crashes on the next iteration.

2. **`final_answer` handling**: If the tool call is `final_answer`:
   - The content is extracted and fake-streamed to the UI in configurable chunks (`final_answer_chunk_size`, default 30 chars) for a natural reading cadence.
   - TTS speaks it (with code blocks replaced by "Code snippet provided.").
   - The response is appended to `chat_history` and the loop terminates.

3. **Normal tool dispatch**: For all other tools:
   - The UI shows a streaming terminal widget *before* dispatch starts, so the user sees what's blocking.
   - `registry.dispatch(tool_name, arguments_raw)` is called (supports both sync and async tools).
   - Duration is measured and displayed.
   - Error detection: results starting with `[TOOL ERROR]` or `[ERROR]` are flagged.

4. **Skill state**: `load_skill` changes the registry directly. The dispatch path drains its structured unlock events and persists them on the resulting tool event for replay in later turns.

5. **Directory tree rendering**: If the tool was `file_system_op` with action `list`, the result is rendered as a visual tree in the UI.

6. **Tool-result cap**: Results larger than `agent.max_tool_result_chars` are truncated before they enter the session log via `MemoryScribe.archive_if_large()`. The complete result is saved under the turn's `tool_results/` directory and the truncated result includes its path. Note: `file_system_op` with action `read` handles its own smart "Top & Tail" truncation natively and is guaranteed to stay under this limit, bypassing the generic fallback while preserving context.

7. **Message assembly**: The tool result is prefixed with `<execution_metrics>` tags, wrapped in `<tool_result>` tags, and appended to `request_messages` with the matching `tool_call_id`.

### 5. Loop Detection

After processing all tool calls in an iteration, a per-turn `StagnationDetector` ([`stagnation.py`](src/agents/stagnation.py)) compares the current iteration's *signature set* against the previous iteration's. Each tool call records its signature via `record_call()`; `check_iteration()` runs once after all calls in the iteration finish.

A signature is: `SHA1(tool_name + sorted_args_json) + "|" + SHA1(tool_result)`

This means two calls are considered identical only if:

- Same tool name
- Same arguments (byte-for-byte after JSON normalization)
- Same result (byte-for-byte)

If the full signature set matches the previous iteration N times consecutively (configurable via `memory.repeat_intercept_threshold`, default 2), a `<system_notice>` is injected:

```bash
STAGNANT LOOP DETECTED: You executed the exact same sequence of tools
{N+1} times consecutively, and the outputs were IDENTICAL every time.
```

The counter resets after injection, giving the model a chance to course-correct.

### 6. Error Recovery

After tool dispatch, if *any* tool returned an error, a `<system_notice>` is appended:

```bash
TOOL EXECUTION FAILED. One or more tools returned an error. Think carefully
about WHY it failed. If it was a simple typo or syntax error, correct your
arguments and try again. If the tool is the wrong approach entirely, attempt
a different strategy.
```

This is unconditional — even one error triggers it. The model sees this notice at the start of its next generation, giving it a chance to self-correct.

### 7. Stuck-Agent Recovery

If the model produces *no tool calls and no text output*, or the budget is blown and it still produced no text, the loop enters stuck-agent recovery:

1. A `stranded_count` increments. After 3 consecutive stranded iterations, the loop force-terminates.

2. `_handle_stuck_agent()` constructs recovery messages:
   - **Budget failure**: Injects a notice demanding an immediate text response via `final_answer`. Calls `budget.force_exhaust()` to guarantee the next iteration strips tools.
   - **Thought failure** (model only emitted thinking, no visible output): Injects a gentler notice asking the model to either use a tool or finalize via `final_answer`.

3. The model's thinking/text output is preserved as an assistant message, truncated to `max_thinking_chars` (default 8000). This ensures the API conversation structure remains valid.

4. **Think Lobotomy**: On the recovery turn following a budget failure or a stranded thought failure, the loop forcibly disables the think channel by explicitly passing `enable_thinking=False` to the kernel request. This prevents small reasoning models from apologizing inside another `<think>` block and getting permanently stuck.

### 8. Normal Termination

The expected and primary path for loop termination is when the model successfully calls the `final_answer` tool.

If the model produces plain text output with no tool calls and no stuck-state conditions (often as a fallback behavior or forced response after budget exhaustion), the text is appended to `chat_history` and the loop breaks cleanly. However, the `final_answer` explicit JSON schema acts as a structural "format attractor" that reliably pulls small reasoning models out of their think channel.

---

## Context Hygiene Pipeline

Context management is arguably the most opinionated part of the system. The philosophy is: **the model should never see stale data if we can help it, but the conversation structure must always remain valid for the API.**

### The Two Layers

| Layer | Mechanism | When |
| --- | --- | --- |
| **Layer 1: Tool output truncation** | `MemoryScribe.archive_if_large()` | Proactively, on every tool call before its result enters the message list |
| **Layer 2: Context budget management** | `manage_context_budget()` in `history.py` | Every iteration, before generation. Phase 1 hollows old tool results; Phase 2 drops oldest messages if still over budget. |

All token estimation flows through a single canonical function: `estimate_tokens()` in `llm_utils.py`, which uses a consistent `len(text) // 4` heuristic. This ensures budget decisions are coherent across all layers.

### Why Hollowing Instead of Removing?

The OpenAI-compatible API requires that every `tool_call` in an assistant message has a corresponding `tool` response message. If you naively drop old tool messages, the API returns HTTP 400. Clearing the *content* while preserving the message structure avoids this entirely.

### Session-Log Request Projection

`SessionLog.to_request()` projects durable `TurnEvent` records into a fresh request payload on every iteration. It prepends `<execution_metrics>` to tool messages, wraps notices and tool results in static XML boundaries, and frames oversized user messages with `<context_document>` after estimating their token count. The projection then runs the sole `manage_context_budget()` pass with the system prompt included, so trimming does not alter the persisted event history.

---

## The Budget System

The budget system has intentional asymmetry:

| Concept | Value | Purpose |
| --- | --- | --- |
| `turn_tool_budget` | 15 (default) | UI-facing. Shown in the sidebar. The "expected" number of tools per turn. |
| `turn_tool_budget * 2` | 30 | The actual hard cutoff. Tools are structurally removed from the request after this many dispatches. |
| `turn_max_iterations` | 20 (default) | Maximum LLM round-trips per turn. A safety valve independent of tool count. |

> [!NOTE]
> The 2x multiplier exists because the soft budget is meant to be a *signal* to the model (via the UI counter) that it should start wrapping up, while the hard budget is a *structural guarantee* that the loop terminates. Models often need a few extra tool calls after being told to stop.

### Budget-Exceeded Tool Responses

When the hard budget is hit mid-iteration (some tool calls in a batch succeed, others don't), the remaining tool calls get stub responses:

```bash
[TOOL ERROR] Absolute tool budget exceeded. Call aborted.
```

> [!WARNING]
> These stubs **must** be appended. You cannot `break` out of the tool-call loop early because every `tool_call` in the assistant message requires a corresponding `tool` response. Breaking would crash the API on the next iteration.

---

## Streaming Architecture

### Threading Model

The agent's `run_loop` executes inside a Textual `@work(thread=True)` worker thread, not on the main event loop. All UI updates from the agent (status changes, stream chunks, widget mounts) are routed through `UIBridgeMixin` as strongly-typed messages (e.g. `StreamChunk`, `TurnResponse`) sent to the UI event loop via `post_message()`. This means UI calls are non-blocking fire-and-forget dispatches. 

> [!IMPORTANT]
> The `ContextVar` propagation in `run_orchestrator_turn` is explicitly maintained because the worker continues to run on a real OS thread (`thread=True`). This "Hybrid Model" preserves zero-latency UI queue posting while avoiding event loop blocking during heavy synchronous agent execution.

`await` expressions inside the worker thread (LLM streaming, async tool dispatch, file I/O) are transparently bridged back to the event loop by Textual's worker infrastructure.

The `StreamHandler` manages a state machine with three panel kinds:

| Kind | UI Panel | Logged To |
| --- | --- | --- |
| `"thinking"` | Dim "Thinking" panel | `thinking_list`, raw buffer |
| `"agent"` | Cyan model-name panel | `agent_list`, raw buffer |
| `"hidden"` | No panel (status bar only) | raw buffer only |

### Panel Lifecycle

1. When a chunk arrives with a *different* kind than the current panel, the old panel is flushed and finalized, then a new panel opens.
2. Leading whitespace in `"agent"` chunks is absorbed into the previous panel to prevent flashing empty panels.
3. Tool call JSON chunks are classified as `"hidden"` — the status bar shows "Formatting Tool Call..." but no panel appears.

### Thinking Tag Decontamination

Some models (especially those running with `think=True` via Ollama) leak `<think>` tags into their `"agent"` content stream. The `ThinkTagAbsorber` ([`stream_filters.py`](src/agents/stream_filters.py)) intercepts these as a stateful per-stream filter:

- `<think>` in agent text → reclassifies to `"thinking"` kind
- `</think>` in agent text → reclassifies back to `"agent"` kind

A tag holdback buffer prevents partial tags (e.g., `<thi`) from being prematurely emitted to the UI.

### TTS Integration

During streaming, agent text is filtered through a `TTSContentFilter` ([`stream_filters.py`](src/agents/stream_filters.py)) that tracks code-fence regions. Code blocks (triple-backtick regions) are replaced with "Code snippet provided." to avoid reading code aloud. At panel transitions and stream end, the TTS buffer is flushed to `tts.speak()`.

---

## Configuration Reference

For all ReAct loop tunables (including context windows, budgets, token limits, and agent behavior parameters), please see the unified **[Configuration Guide](CONFIG.md)**.

---

## Crash Recovery

If the loop throws an unhandled exception at any point:

1. The error is displayed in the UI.
2. Telemetry emits `AGENT_LOOP_ERROR`.
3. `scribe.write_turn()` is called in a `try/except` to persist whatever history was accumulated, ensuring no work is lost.

The loop **never crashes the TUI**. All exceptions are caught at the `run_loop` boundary.

---

## Design Decisions & Rationale

### Why `final_answer` exists

The `final_answer` tool exists because models frequently struggle with "just stop and talk," especially when reasoning paths lead them to:

- Trail off mid-thought without committing to a response
- Output raw JSON or XML instead of natural language
- Get stuck inside `<think>` channels and never emit standard markdown

The fake-streaming (chunked replay) of `final_answer` content preserves the visual experience of real streaming.

### Why two-tier budgets

A single hard budget creates a cliff: the model is happily calling tools, then suddenly can't. The two-tier system lets the UI show "budget: -3" as a visual warning before the structural lockout kicks in, giving the model softer pressure to wrap up.

### Why signature-based loop detection (not just name-based)

Name-only detection would flag legitimate retry patterns (e.g., reading the same file after editing it). By hashing both the arguments *and* the result, we only flag truly stagnant loops where the model is doing the exact same thing and getting the exact same output.

### Why tool results are wrapped in `<tool_result>` tags

XML-style wrapping gives the model a clear structural boundary for tool output. Without it, models frequently confuse tool output with their own prior text, especially when tool results contain natural language or code. The static `<tool_result>` tags (rather than dynamic UUID-suffixed boundaries) improve model pattern recognition across iterations.

### Why `<system_notice>` instead of system messages

System messages have different attention characteristics depending on the model. Some models treat system messages as lower priority than user messages. By injecting notices as `role: "user"` with `<system_notice>` XML tags, we ensure they receive the same attention weight as user input while remaining visually distinct in the conversation log.
