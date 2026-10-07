# Prompt Architecture

Citrine enforces behavior through structural code constraints, not long-winded system prompt instructions. If we want the agent to follow a rule, we build the guardrail into Python rather than pleading with the model in prose.

| Rule | Enforced By | Not By |
| --- | --- | --- |
| Stopping after budget | Stripping tools from the API request | Prompt text saying "please stop" |
| Workspace isolation | `WorkspaceContext._resolve_path()` sandbox checks | A system prompt reminder to "stay in the workspace" |
| Final answer off-ramp | `final_answer` strict JSON schema call | A directive asking the model to "summarize your results" |
| KV cache stability | Bit-for-bit identical prefix & `call_tool` meta-dispatcher | Asking the model to ignore changing tool definitions |

The system prompt defines identity and active context. The surrounding architecture physically prevents the model from violating operational boundaries.

---

## The Layered Prompt Model (L0–L6)

Citrine structures prompt generation across seven distinct layers:

### L0: Token Control

Controls generation at the inference engine before tokens become text.

- **Sampling:** `llm.chat_temperature` sets the temperature for every request. Citrine does not switch sampling by task mode.
- **Backend Parameters:** Per-backend keys in `llm.backends.<name>` (for example llama.cpp `min_p`, `top_k`, `seed`, `cache_prompt`) pass through LiteLLM's `extra_body`. Ollama options (`num_keep`, `keep_alive`, `seed`) are mapped by `LLMAdapter`.

### L1: Context Layout & KV Cache Invariance

Where tokens sit in the context window directly controls prompt caching and prefill latency.

Local inference engines (Ollama, llama.cpp, vLLM) cache the key-value (KV) states of prompt tokens. Any change to token $N$ invalidates the cache for all tokens from $N$ to the end of the window.

To guarantee maximum prefix cache hits across multi-turn sessions, Citrine enforces strict prefix invariance assembled by `PromptBuilder` (`src/agents/prompt_builder.py`):

1. **Stable Prefix (Token 0):** `messages[0]` is the system prompt, assembled in this order: `identity.md`, success criteria (from `os_prompts_config.yaml`, with a built-in fallback), `FILE_TREE.md` (agent mode only), `MEMORY.md`, `USER.md`, the `<environment>` block, then the `plan` or `chat` mode block. `FILE_TREE.md`, `MEMORY.md`, and `USER.md` are wrapped in `<system_file name="...">` tags.
2. **Static Tool Schemas:** `ToolRegistry.get_litellm_tools()` emits an immutable schema array per session (the 10 baseline tools including `call_tool`). Loading skills does not mutate the LiteLLM tool definition array. Instead, dynamic tools run through the `call_tool` meta-dispatcher, keeping the prefix cache warm.
3. **Session-Stable Environment:** The `<environment>` block at the end of the system prompt carries only per-session anchors: `session_id`, `current_workspace`, `context_window_limit`, `active_backend`, and `active_model`.
4. **Volatile Per-Turn Telemetry:** Data that changes every turn (current time, turn number, idle gap, context usage, git branch and dirty-file count, unlocked skills) is stamped onto that turn's user message as a `<system_notice>` YAML block. Scratchpad notes follow in a `<scratchpad>` block. This keeps `messages[0]` untouched. When `_auto_frame_large_payloads` wraps a big user message in `<context_document>`, the notice stays outside the wrapper.
5. **Tail-Only Growth:** Subsequent conversation turns append strictly to the tail of `chat_history`.

Automated regression tests in `tests/agents/test_kv_cache_invariance.py` assert that `messages[0]` and tool schema arrays remain identical byte-for-byte across skill loads and multi-step ReAct iterations.

### L2: Instruction Design

How instructions inside the prompt are drafted:

- **Affirmative Framing:** Negative constraints fail under additive attention mechanisms ("Do not write logs" activates token embeddings for "logs"). We write positive directives: "Record exclusively long-term architectural traits."
- **XML Scoping:** Core criteria live in isolated, explicit XML tags (`<success_criteria>` and `<failure_conditions>`).
- **High-Density Bullets:** No narrative filler or polite conversational padding. Every bullet targets a specific failure mode observed in production evals.

### L3: Reasoning & Thinking Channels

Handling test-time compute across reasoning models (DeepSeek-R1, QwQ, o-series):

- **Native `<think>` Blocks:** Reasoning models think unhindered in their native reasoning channels.
- **Thinking Escapes:** Reasoning models often get stuck endlessly analyzing without taking action. Mandating the `final_answer` tool provides a structural syntactic sink that pulls the model out of the thought stream.
- **Think Lobotomy (Recovery Turns):** When an agent loops or freezes inside `<think>` blocks, recovery turns set `enable_thinking=False` in the request, forcing immediate plain-text or tool actions.

### L4: Action Interface

How the model communicates with tools:

- **Self-Documenting Schemas:** Parameter names act as micro-prompts. Clear names (`path`, `pattern`, `start_line`) guide generation far better than cryptic abbreviations.
- **Pydantic Source of Truth:** Tool schemas derive directly from type-annotated Python signatures via `@toolbox.tool()`. We never write raw JSON schemas by hand.
- **Argument Sanitization:** All tool arguments pass through `tool_parser.sanitize_json_arguments()`, resolving unescaped newlines, trailing commas, and single-quote issues common in local model outputs.

### L5: Progressive Disclosure & Dynamic Dispatch

Scaling capabilities without context bloat:

- **Baseline Footprint:** Startup prompts include only the 10 baseline tools (~1,200 tokens).
- **Skill Activation:** Specialized capabilities (AST code intelligence, terminal bash commands, session recall) live in markdown playbooks under `skills/`.
- **Meta-Dispatch via `call_tool`:** When a skill is loaded via `load_skill`, the agent reads the tool documentation from the playbook and invokes it via `call_tool(name="run_bash_command", arguments={"command": "ls"})`. The base schema array never mutates.

### L6: Assurance Boundaries

`SessionLog.to_request()` wraps every event in static, unambiguous XML tags before sending payloads to LiteLLM:

- `<tool_result>`: Isolates tool outputs from assistant text. An `<execution_metrics elapsed_ms="..." turn="..." />` tag precedes it when timing is known.
- `<system_notice>`: Standardized mid-loop feedback (budget alerts, stagnation warnings, approval rejections) and the per-turn telemetry block.
- `<scratchpad>`: The agent's running notes, stamped next to the per-turn `<system_notice>` telemetry.
- `<environment>`: Session anchors (workspace, context window, backend, model) at the tail of the system prompt.
- `<system_file name="...">`: Wraps injected `FILE_TREE.md`, `MEMORY.md`, and `USER.md` content.
- `<evicted_history>`: One-line tombstone summaries left behind when old turns are pruned to stay within context budgets.
- `<context_document>`: Wraps large user inputs to prevent prompt injection or confusion with instructions.

---

## Hard Rules

1. **Never anchor on parameter counts:** Telling a model "You are a 70B model" has zero mechanistic benefit.
2. **Never distill identities:** Telling local models to "pretend you are Claude" degrades reasoning when tokenizer distributions clash.
3. **No negative parallelism:** State what the code must do, not what it must avoid doing.
4. **All XML tags are static:** Do not invent ad-hoc tags at runtime. Stick strictly to the documented schema boundaries.
