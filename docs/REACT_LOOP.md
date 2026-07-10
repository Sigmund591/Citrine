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
| [`agent_loop.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py) | The `ReActAgent` class: turn setup, the main loop, tool dispatch, budget enforcement, stuck-agent recovery. Uses `DispatchResult` / `TurnContext` dataclasses for structured state flow. |
| [`interfaces.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/interfaces.py) | Defines `AgentUIBridge` protocol establishing the formal typing boundary between the agent and the TUI |
| [`history.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/history.py) | Context hygiene: unified `manage_context_budget()` (two-phase hollowing + trimming), history append |
| [`llm_utils.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/llm_utils.py) | Canonical `estimate_tokens()` function (all callers route here), plus `truncate_output()` / `truncate_head()` |
| [`streaming.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/streaming.py) | `StreamHandler`: real-time streaming, thinking/agent panel management, TTS routing |
| [`tool_parser.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/tool_parser.py) | Regex-based XML tool-call extraction from raw text output |
| [`schemas.py`](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/schemas.py) | `KernelRequest` / `KernelResponse`: Pydantic-validated payloads for all LLM communication |

### Dependency Flow

```text
User Message
    │
    ▼
execute_turn()          ◄── Turn setup, session scoping, semantic injection
    │
    ▼
run_loop()              ◄── The bounded ReAct loop (max N iterations)
    │
    ├──► PromptMiddleware.format_request() ◄── Message sanitization, metadata, and auto-framing (middleware.py)
    │
    ├──► manage_context_budget()          ◄── Two-phase context window management (history.py)
    │
    ├──► StreamHandler.stream_response() ◄── Streaming generation + UI panels (streaming.py)
    │       │
    │       └──► KernelAdapter.generate_stream()  ◄── LiteLLM transport (kernel_adapter.py)
    │
    ├──► Tool dispatch (registry.dispatch)
    │
    ├──► Loop detection (_sig + result hashing)
    │
    └──► Stuck-agent recovery (_handle_stuck_agent)
```

---

## Turn Lifecycle

Every user message initiates a **turn**. A turn is the full lifecycle from user input to final agent response. Here is exactly what happens, in order:

### Phase 1: Turn Setup (`execute_turn`)

1. **Turn ID**: A UUID is generated. This is the primary key for telemetry, artifact paths, and session logs.

2. **Session Scoping**: A turn directory is created under `.citrine/sessions/{session_id}/turns/{turn_id}/`. The tool executor's `session_dir` and `output_folder` are pointed here.

3. **Tool Scope Reset**: All previously discovered (skill-unlocked) tools are cleared. The loop then re-scans `chat_history` for any `allowed-tools:` markers from previously loaded skills and re-unlocks them. This ensures tool availability is always deterministic and reproducible from the session history alone.

4. **Raw Logging**: The user's goal is appended to `session_raw.log` with a timestamp header.

5. **System Prompt Assembly**: `prompt_builder.build_master_index_prompt()` constructs the system message from context files (`identity.md`, `FILE_TREE.md`, `MEMORY.md`, etc.). The active execution mode (set via `/agent`, `/plan`, or `/chat` slash command) is passed here and gates what gets included:

   | Component | Agent | Plan | Chat |
   | :--- | :---: | :---: | :---: |
   | `identity.md` | ✓ | ✓ | ✓ |
   | `AGENTS.md` | ✓ | ✓ | — |
   | `<available_skills>` | ✓ | ✓ | — |
   | `<success_criteria>` / `<failure_conditions>` | ✓ (full) | ✓ (full) | ✓ (minimal) |
   | `FILE_TREE.md` | ✓ | ✓ | — |
   | `MEMORY.md` / `USER.md` | ✓ | ✓ | ✓ |
   | Scratchpad notice | ✓ | ✓ | — |

6. **Semantic Auto-Injection (Level 3 Memory)**: If the user's message is longer than 5 characters and a `SemanticSearchManager` is available:
   - The workspace semantic index is synced.
   - The top-K most relevant memory chunks are retrieved.
   - These are injected into the system prompt inside `<semantic_memory_injection>` tags.
   - This is invisible to the user and happens on every turn.

### Phase 2: The Loop (`run_loop`)

If not in `/chat` mode, the scratchpad notice is appended to the system content. A `<mode>` XML block is then injected for `/plan` or `/chat` modes to declare intent to the model. `PromptMiddleware.format_request()` builds the initial request payload.

The loop runs for up to `turn_max_iterations` iterations (default: 20). In `/chat` mode, the `KernelRequest` `tools` field is restricted to `{final_response, research_op}` on every iteration regardless of budget state — this is enforced architecturally, not via prompt text.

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

2. **`final_response` handling**: If the tool call is `final_response`:
   - The content is extracted and fake-streamed to the UI in configurable chunks (`final_response_chunk_size`, default 30 chars) for a natural reading cadence.
   - TTS speaks it (with code blocks replaced by "Code snippet provided.").
   - The response is appended to `chat_history` and the loop terminates.

3. **Normal tool dispatch**: For all other tools:
   - The UI shows a streaming terminal widget *before* dispatch starts, so the user sees what's blocking.
   - `registry.dispatch(tool_name, arguments_raw)` is called (supports both sync and async tools).
   - Duration is measured and displayed.
   - Error detection: results starting with `[TOOL ERROR]` or `[ERROR]` are flagged.

4. **Skill detection**: If the tool was `read_file` targeting a `skills/*/SKILL.md` or `load_skill`, the result is parsed for `allowed-tools:` markers, and those tools are dynamically unlocked in the registry.

5. **Directory tree rendering**: If the tool was `list_dir` or `file_system_op` with action `list`, the result is rendered as a visual tree in the UI.

6. **Dynamic truncation**: Tool results are truncated based on *remaining* context budget, not a static limit:

   ```python
   safe_token_budget = max(1000, context_window - current_tokens - 1000)
   MAX_TOOL_RESULT_CHARS = min(max_tool_result_chars_base, safe_token_budget * 3)
   ```

   If a result exceeds this (and isn't from `read_file` / `file_system_op`), the full output is saved to disk and the model gets a truncated version with a notice pointing to the file.

7. **Message assembly**: The tool result is wrapped in `<tool_result>` tags and appended to `request_messages` with the matching `tool_call_id`.

### 5. Loop Detection

After processing all tool calls in an iteration, the loop compares the current iteration's *signature set* against the previous iteration's.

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
   - **Budget failure**: Injects a notice demanding an immediate `final_response`. Sets `tools_used` to `budget * 2` to guarantee the next iteration strips tools.
   - **Thought failure** (model only emitted thinking, no visible output): Injects a gentler notice asking the model to either use a tool or finalize.

3. The model's thinking/text output (even if it was empty visible text) is preserved as an assistant message, truncated to `max_thinking_chars` (default 8000). This ensures the conversation structure remains valid.

### 8. Normal Termination

If the model produces text output with no tool calls and no stuck-state conditions, the text is appended to `chat_history` and the loop breaks cleanly.

---

## Context Hygiene Pipeline

Context management is arguably the most opinionated part of the system. The philosophy is: **the model should never see stale data if we can help it, but the conversation structure must always remain valid for the API.**

### The Two Layers

| Layer | Mechanism | When |
| --- | --- | --- |
| **Layer 1: Tool output truncation** | `_truncate_and_save_tool_result()` in `agent_loop.py` | Proactively, on every tool call before its result enters the message list |
| **Layer 2: Context budget management** | `manage_context_budget()` in `history.py` | Every iteration, before generation. Phase 1 hollows old tool results; Phase 2 drops oldest messages if still over budget. |

All token estimation flows through a single canonical function: `estimate_tokens()` in `llm_utils.py`, which uses a consistent `len(text) // 4` heuristic. This ensures budget decisions are coherent across all layers.

### Why Hollowing Instead of Removing?

The OpenAI-compatible API requires that every `tool_call` in an assistant message has a corresponding `tool` response message. If you naively drop old tool messages, the API returns HTTP 400. Clearing the *content* while preserving the message structure avoids this entirely.

### Metadata Injection & Prompt Middleware

`PromptMiddleware.format_request()` (in `middleware.py`) injects `[Metadata: Time={timestamp} | Turn={turn}]` prefixes into every user and tool message. This was originally promised by `identity.md` but never actually implemented — the comment in the code calls this the "SPITEFUL PATCH."

It also strips whitespace from assistant messages to prevent models like Gemma 4 from emitting early stop tokens when `tool_calls` are present in the message. Furthermore, it implements the **Auto-Framing Pipeline** by wrapping extremely large user payloads in `<context_document>` tags.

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

Some models (especially those running with `think=True` via Ollama) leak `<think>` tags into their `"agent"` content stream. The stream handler intercepts these:

- `<think>` in agent text → switches to `"thinking"` kind
- `</think>` in agent text → switches back to `"agent"` kind

A tag holdback buffer prevents partial tags (e.g., `<thi`) from being prematurely emitted to the UI.

### TTS Integration

During streaming, agent text is buffered for TTS. Code blocks (triple-backtick regions) are tracked with a toggle and replaced with "Code snippet provided." to avoid reading code aloud. At panel transitions and stream end, the TTS buffer is flushed to `tts.speak()`.

---

## Configuration Reference

All tunables live in `.citrine/config.yaml`. Here are the ones that directly control the ReAct loop:

### `kernel:` section

| Key | Default | Effect |
| --- | --- | --- |
| `context_window` | 65536 | Total context budget in tokens. Drives all trimming/clearing math. |
| `max_output_tokens` | 32768 | Max tokens the model can generate per iteration. |
| `chat_temperature` | 0.5 | Temperature for the main agent loop. |
| `enable_model_thinking` | true | Passes `think=True` to Ollama for out-of-band reasoning. |
| `turn_tool_budget` | 15 | Soft tool budget (UI display). Hard budget is 2× this. |
| `turn_max_iterations` | 20 | Max LLM round-trips per turn. |

### `agent:` section

| Key | Default | Effect |
| --- | --- | --- |
| `max_thinking_chars` | 8000 | Max chars preserved from thinking blocks in stuck-agent recovery. |
| `final_response_chunk_size` | 30 | Char chunk size for fake-streaming `final_response` output. |
| `max_tool_result_chars` | 12000 | Base cap on tool output before truncation. Dynamically scaled. |
| `semantic_auto_inject_top_k` | 3 | Number of semantic memory results auto-injected per turn. |
| `stream_flush_ms` | 150 | Min interval between UI flushes during streaming. |
| `stream_telemetry_interval` | 10 | Recalculate tok/s every Nth chunk. |

### `memory:` section

| Key | Default | Effect on the loop |
| --- | --- | --- |
| `repeat_intercept_threshold` | 2 | Consecutive identical tool-call sequences before loop-detection fires. |

---

## Crash Recovery

If the loop throws an unhandled exception at any point:

1. The error is displayed in the UI.
2. Telemetry emits `AGENT_LOOP_ERROR`.
3. `scribe.write_turn()` is called in a `try/except` to persist whatever history was accumulated, ensuring no work is lost.

The loop **never crashes the TUI**. All exceptions are caught at the `run_loop` boundary.

---

## Design Decisions & Rationale

### Why `final_response` is a tool

The `final_response` tool exists because models frequently struggle with "just stop and talk to the user." By making the final response a *tool call*, the model is forced into the same structured output path it uses for everything else. This eliminates a whole class of bugs where models:

- Emit tool calls *and* text in the same response (ambiguous intent)
- Trail off mid-thought without committing to a response
- Output raw JSON or XML instead of natural language

The fake-streaming (chunked replay) of `final_response` content preserves the visual experience of real streaming.

### Why two-tier budgets

A single hard budget creates a cliff: the model is happily calling tools, then suddenly can't. The two-tier system lets the UI show "budget: -3" as a visual warning before the structural lockout kicks in, giving the model softer pressure to wrap up.

### Why signature-based loop detection (not just name-based)

Name-only detection would flag legitimate retry patterns (e.g., reading the same file after editing it). By hashing both the arguments *and* the result, we only flag truly stagnant loops where the model is doing the exact same thing and getting the exact same output.

### Why tool results are wrapped in `<tool_result>` tags

XML-style wrapping gives the model a clear structural boundary for tool output. Without it, models frequently confuse tool output with their own prior text, especially when tool results contain natural language or code. The static `<tool_result>` tags (rather than dynamic UUID-suffixed boundaries) improve model pattern recognition across iterations.

### Why `<system_notice>` instead of system messages

System messages have different attention characteristics depending on the model. Some models treat system messages as lower priority than user messages. By injecting notices as `role: "user"` with `<system_notice>` XML tags, we ensure they receive the same attention weight as user input while remaining visually distinct in the conversation log.
