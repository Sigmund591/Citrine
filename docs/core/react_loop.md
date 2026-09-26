# The ReAct Loop

> How Citrine actually runs code and talks to models.

## Overview

![Citrine ReAct Execution Loop](images/Citrine_ui_work_group.png)

The ReAct loop (`src/agents/agent_loop.py`) isn't just a simple "generate -> run tool -> generate" cycle. It actively manages context windows, breaks infinite loops, and stops itself from blowing token budgets, all while streaming output to the UI.

We don't trust the model to behave. If there's a rule we can enforce in code instead of the system prompt, we do it in code.

---

## Where Things Live

| File | What it does |
| --- | --- |
| `agent_loop.py` | The main engine. Runs the loop, orchestrates tool dispatch, and un-sticks the model. |
| `hitl.py` | Human-in-the-loop approval gating, file edit diff previews, and confirmation polling. |
| `response_parser.py` | Extracts actionable next steps and sanitizes leaked tool/parameter tags from responses. |
| `tool_target.py` | Resolves human-readable target labels for UI widgets/telemetry and detects skill activations. |
| `turn_budget.py` | State machine enforcing soft/hard tool budgets, turn iterations, and stranded limits. |
| `turn_bootstrap.py` | Sets up the environment before the loop starts (creating folders, gathering Git status, building the prompt). |
| `stagnation.py` | Catches the model when it gets stuck in a loop repeating the same command. |
| `interfaces.py` | The boundary between the agent logic and the UI (Textual or Web). |
| `session_log.py` | Keeps track of the conversation without mutating the actual saved history. |
| `history.py` | Manages the context window by hollowing out old tool results or dropping old messages. |
| `llm_utils.py` | The only place we count tokens (`estimate_tokens()`). |
| `streaming.py` | Handles live UI updates and routes text to the TTS engine. |
| `tts_filter.py` | Stops the text-to-speech engine from trying to read raw code blocks out loud. |
| `tool_parser.py` | Catches tool calls the model accidentally wrapped in XML instead of JSON. |
| `schemas.py` | Data objects for requests and logging. |

### Dependency Flow

```text
User Message
    │
    ▼
execute_turn()          ◄── Delegates setup to bootstrap_turn()
    │
    ├──► bootstrap_turn()                 ◄── Creates folders, gathers environment, builds prompt
    │
    ▼
run_loop()              ◄── The main loop (max 20 iterations)
    │
    ├──► SessionLog.to_request()          ◄── Trims history to fit context window
    │
    ├──► StreamHandler.stream_response()  ◄── Streams text to UI panels
    │       │
    │       └──► KernelAdapter.generate_stream()  ◄── Talks to the LLM
    │
    ├──► extract_xml_tools()              ◄── Fallback tool parser
    │
    ├──► Tool dispatch                      ◄── Runs the actual tools (prompts user if gated)
    │
    ├──► Loop detection                   ◄── Catches repeating errors
    │
    └──► Stuck-agent recovery             ◄── Rescues frozen models
    │
    ▼
Post-turn finalization  ◄── Saves logs, updates memory index
```

---

## The Turn Lifecycle

When the user sends a message, a "turn" begins. Here's exactly what happens:

### Phase 1: Setup

Before talking to the model, we set up the environment:

1. **Directories:** We create a dedicated folder (`.citrine/sessions/.../turns/...`) to hold tool outputs and artifacts for this turn.
2. **Tool Reset:** We reload the active tools.
3. **Environment Anchor:** We inject the current time, context budget, and Git status.
4. **Memory Sync:** We rebuild `MEMORY.md` so the model has the latest facts.
5. **Prompt Assembly:** We stitch together the master prompt from disk files (`identity.md`, `MEMORY.md`, `FILE_TREE.md`).
6. **Logging:** We log the start of the turn.

### Phase 2: The Loop

We hand the assembled prompt to `run_loop`. It runs up to 20 times.

- We enforce a soft tool budget (15 tools) and a hard tool budget (30 tools).
- In `/chat` mode, the model is only allowed to use `final_answer` and `web_search`.
- Gated tools (`run_bash_command`, `write_file`) pause the loop to wait for human approval.

### Phase 3: Finalization

When the loop finishes (or crashes), we write the transcript to the SQLite database and fire the `TURN_END` event.

---

## Inside the Loop

Every iteration follows these steps:

### 1. Build the Request

We check for a `working_memory.md` file and inject it. Then we build the payload:

- **Budget Check (`manage_context_budget`):** We make sure the payload fits. If it doesn't, we first hollow out old tool results (leaving a stub like `[Cleared | read_file | 50 lines | OK]`). If it's still too big, we drop the oldest messages entirely and leave a 1-line summary in an `<evicted_history>` block. We always evict tools and their parent assistant messages together to keep the OpenAI API happy.
- **Auto-Framing:** If the user pastes a massive block of text, we wrap it in `<context_document>` tags so the model knows it's reading a document.

### 2. Check Budgets

- **Soft Limit:** At 15 tools, we inject a notice telling the model to wrap it up.
- **Hard Limit:** At 30 tools (or 19 iterations), we cut the model off. We strip out all tools from the request and force `enable_thinking` to `False` so it has to answer immediately in plain text.

### 3. Stream and Parse

We stream the response to the UI. As it streams, we watch for XML tool calls (like `<tool_call>...`) in case the model failed to use native JSON tool calling. We specifically ignore anything wrapped in a markdown blockquote or code block so we don't accidentally execute a code example.

### 4. Run Tools

If the model calls tools, we run them:

- **Validation:** We parse the JSON once. If it's broken, we inject an error instead of crashing.
- **`final_answer`:** If the model calls `final_answer`, we stop the loop and show the result. Any other tools requested in the same batch get skipped.
- **Human Approval:** If it's a gated tool (like a bash command or file edit), we pause, show the user a preview (like a file diff), and wait. If they reject it, we log `[TOOL SKIPPED]`.
- **Archival:** If a tool output is larger than 12,000 characters, we save it to disk and give the model a truncated excerpt.

### 5. Check for Loops

We look at the last 4 iterations. If the model runs the exact same tool with the exact same output 2 times in a row (ignoring numbers), we inject a warning: "STAGNANT LOOP DETECTED".

### 6. Unstick the Agent

If the model outputs no text and calls no tools 3 times in a row, we force-terminate. If it gets stuck apologizing inside a `<think>` block, we strip the think channel entirely for the next turn ("Think Lobotomy") so it's forced to act.

---

## Design Decisions

### Why `final_answer` exists

Models are bad at stopping. They trail off, output raw JSON, or get stuck inside `<think>` blocks. Giving them a concrete `final_answer` tool with a strict JSON schema gives them a reliable off-ramp.

### Why two-tier budgets

A single hard cutoff is jarring. Giving a soft warning at 15 tools lets the model wrap up its thoughts before we pull the plug at 30.

### Why we strip digits in loop detection

If we just checked exact outputs, a fluctuating timestamp or line number would make an identical failure look like progress. Stripping digits from the first 500 characters catches models that are truly stuck running the same bad command.

### Why we use `<tool_result>` tags

Models easily confuse their own text with tool output. Explicit XML tags give them a hard visual boundary.

### Why `<system_notice>` goes under `role: "user"`

Some models ignore system messages. Emitting warnings as a user message forces the model to pay attention.
