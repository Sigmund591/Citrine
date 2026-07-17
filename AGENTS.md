---
---
<project_identity>

# Citrine: Agentic Rulebook

**Target:** AI Coding Agents (like yourself) modifying the Citrine repository.
**Framework:** Textual (Async TUI), LiteLLM.
</project_identity>

<workspace_skills>

## USEFUL SKILLS

To efficiently work in this repository, you should proactively load the following skills using the `load_skill` tool:

- **`code-intelligence`**: Essential for codebase navigation, structural analysis, and surgical file modifications.
- **`version-control`**: Essential for interacting with Git (status, diffs, commits).
- **`terminal-ops`**: Essential for running bash commands and environment operations.

</workspace_skills>

<documentation_pointers>

## ARCHITECTURE POINTERS

Always verify system behavior before making assumptions. If you need deep architectural context to complete a task, read these reference files:

- **Prompting Conventions:** `docs/PROMPT_ARCHITECTURE.md` (Read for "Less is More" and XML boundary constraints)
- **ReAct Loop & Streaming:** `docs/REACT_LOOP.md` (Read for the execution pipeline, stuck-agent recovery, and UI bridge)
- **UI Conventions:** `docs/UI_CONVENTIONS.md` (Read before touching any widgets in `src/ui/`)
- **Memory Architecture:** `docs/MEMORY_SYSTEM.md` (Read for understanding the semantic router and Dream/Librarian lifecycle)
- **Tool Registry (CitrineToolBox):** `docs/TOOL_SYSTEM.md` (Read before modifying tool definitions or the dispatch pipeline)
- **Kernel & Telemetry:** `docs/KERNEL.md` (Read for LiteLLM adapters and metric emissions)
- **Configuration Engine:** `docs/CONFIG.md` (Read for runtime config overrides and validation)
- **TTS Engine:** `docs/TTS_CONVENTIONS.md` (Read for text-to-speech routing)
- **Wiki Generator:** `docs/MEMORY_SYSTEM.md` (Read for the startup workspace summarization workflow)
</documentation_pointers>

<feature_development>

## ADDING NEW FEATURES

1. **Incremental Delivery:** Build features incrementally. Write the core logic, test it, and iterate before expanding to multiple files.
2. **TUI Threading (CRITICAL):** If adding UI features, keep the `textual` async event loop unblocked at all times. Background threads must route UI updates through `src/ui/bridge.py` using `self.ui._invoke()`. Wrap heavy I/O (like file writes) in `asyncio.to_thread`.
3. **Tool Creation:** All new tools must use the `@toolbox.tool()` decorator from `src.tools.tool_executor`. Use explicit Pydantic-compatible type annotations (e.g., `Annotated[str, Field(...)]`) so `CitrineToolBox` can enforce strict schema validation.
</feature_development>

<refactoring_rules>

## HANDLING REFACTORS

1. **Preserve the API:** When refactoring core modules (`kernel_adapter.py`, `agent_loop.py`), ensure external method signatures remain identical unless explicitly requested by the user.
2. **Prompt Refactoring:** If refactoring `.citrine/prompts/*.md`, you MUST explicitly isolate boundaries into `<success_criteria>` and `<failure_conditions>` tags. Try to use Affirmative Redirection when writing success criteria, though negative framing is perfectly acceptable in failure conditions.
3. **Verify Execution:** Run the TUI (`python main.py`) after a major refactor to verify the UI event loop isn't frozen or crashing on startup.
</refactoring_rules>

<testing_protocol>

## CREATING UNIT TESTS

1. **Framework:** Use `pytest`.
2. **Location:** Place tests in the `tests/` directory mirroring the `src/` structure (e.g., `tests/ui/test_bridge.py`).
3. **Mocking:** Heavily mock LLM network calls (e.g., `litellm.acompletion`) and filesystem writes. Mock all external network interactions during unit tests.
4. **Execution:** Verify your tests by running `pytest tests/<target_file>` before considering the testing task complete.

## AGENT EVALUATIONS (LLM-as-a-Judge)

When modifying the core `ReActAgent` loop, `PromptMiddleware`, or the system prompts, you must verify that the underlying LLM can still successfully follow tool schemas without context collapse.

1. **Harness:** Use the test harness at `evals/run_evals.py` to test models against real tasks.
2. **Execution:** Run the harness with a supported model: `PYTHONPATH=. .venv/bin/python evals/run_evals.py qwen35_9b_citrine:latest` (or `gemma4_12b_citrine:latest`, `ornith_9b_citrine:latest`).
3. **Mock Constraints:** The test harness utilizes a `MockUI` and `MockScribe`. Keep their synchronous stub methods strictly synchronous, as `agent_loop.py` often calls them synchronously, which will silently swallow coroutines and result in an empty test trace.
</testing_protocol>

<commit_protocol>

## COMMIT MESSAGES

When writing commit messages for your changes, use the Conventional Commits format:

- `feat(scope): ...` for new features
- `fix(scope): ...` for bug fixes
- `refactor(scope): ...` for structural changes without new features
- `docs(scope): ...` for documentation updates
- `test(scope): ...` for adding tests

**Body:** Always include a bulleted list explaining *why* the change was made and the *impact* on the system, rather than just restating *what* the code diff shows.
</commit_protocol>

<architecture_guardrails>

## ARCHITECTURAL GUARDRAILS

These rules codify anti-patterns that were identified and resolved. Do not reintroduce them.

### Token Estimation

- **Single source of truth:** All per-message token estimation MUST go through `src/utils/llm_utils.estimate_tokens()`. Route all per-message token estimation exclusively through this utility instead of importing `tiktoken`, calling `litellm.token_counter()` for per-message estimates, or inlining your own `len // N` heuristic. The one exception is `kernel_adapter.py`, which uses `litellm.token_counter(messages=...)` for full-payload telemetry.

### Context Management

- **One function, two phases:** Context window management is handled by `history.manage_context_budget()`. Maintain all context window management strictly within this existing two-phase function (hollow old tool results → drop oldest messages). If the logic needs to change, modify this existing function.
- **Maintain tool invariants:** The OpenAI-compatible API requires every `tool_call` in an assistant message to have a matching `tool` response. Phase 1 hollows content, Phase 2 drops messages — but both preserve this invariant. When dropping messages, you must remove tool messages together with their parent assistant message.

### XML Boundaries

- **Static tags only:** Tool results use `<tool_result>` / `</tool_result>`. System notices use `<system_notice>` / `</system_notice>`. Use strictly static XML tag names for all structural boundaries. Static tags improve model pattern recognition across iterations.

### Terminal Contracts & Think Channels

- **The `final_answer` Attractor:** Enforce the use of the `final_answer` tool for all terminal responses. Small reasoning models (like DeepSeek R1 or QwQ) will often compose their entire final answer inside a `<think>` block and stop generating. The explicit JSON schema of the `final_answer` tool acts as a structural "format attractor" that successfully pulls them out of the think channel.
- **Think Lobotomy on Recovery:** When the agent exhausts its budget or gets stranded in a pure-thought loop, the recovery turn MUST explicitly pass `think=False` to the backend (via `KernelAdapter`). This forcibly disables the think channel for one turn, preventing the model from burying its apology inside another `<think>` block and getting stuck forever.

### Background Agents

- **Inherit from `BackgroundAgent`:** All background LLM maintenance agents (Dream, Librarian, Wiki, or any future ones) must inherit from `src/agents/background_agent.py`. Use its `_call_with_tools()` and `_extract_tool_calls()` methods instead of writing inline `KernelRequest` construction and `json.loads(args_raw)` boilerplate.

### Main.py Discipline

- **Extract, don't expand:** `main.py` (`CitrineOS`) should stay under ~800 LOC. If adding a self-contained feature (50+ lines), extract it into a mixin under `src/ui/mixins/` and add it to the `CitrineOS` MRO. Existing mixins: `UIBridgeMixin`, `MurmurMixin`, `SessionMixin`.
- **No blocking in the event loop:** Keep Textual's async event loop fully unblocked at all times. Background work goes through `@work(thread=True)` or `asyncio.to_thread()`.

### History Management

- **`chat_history` is the single source of truth.** `request_messages` is rebuilt from `chat_history` every iteration in `run_loop`. Maintain `chat_history` as the exclusive state record. Any additions to `request_messages` must be simultaneously appended to `chat_history` (except for ephemeral system notices).

### Dead Code

- **Delete dead code entirely.** If a function has no callers, remove it completely since Git preserves history. Ensure the codebase remains clean of commented-out code blocks or "currently disabled" features.

### Module Boundaries (Separation of Concerns)

Every core module has a purpose header with explicit `# Owns:` and `# Does NOT own:` boundary markers. **Read the header before modifying a file.** These are the authoritative contracts:

- **agent_loop.py** — Owns the ReAct iteration cycle. Does NOT own turn setup (`turn_bootstrap.py`), stagnation detection (`stagnation.py`), JSON argument sanitization (`tool_parser.py`), stream content filtering (`stream_filters.py`), prompt policy text (`.citrine/prompts/` files), UI orchestration (work group lifecycle, response mounting — handled by `bridge.py` via `prepare_turn`/`present_turn_response`), or special-tool UI rendering (skill labels, directory trees — handled by `tool_observer.py`).
- **tool_observer.py** — Owns `UIToolObserver` (production) and `NullToolObserver` (headless). Handles special-tool UI rendering: skill name detection, directory tree rendering, and error terminal creation. Does NOT own tool dispatch (`agent_loop.py`), protocol definitions (`interfaces.py`), or widget implementations (`src/ui/`).
- **turn_bootstrap.py** — Owns pre-loop per-turn setup: directory creation, tool-unlock replay, semantic injection, prompt assembly. Does NOT own the iteration loop or session state binding.
- **stagnation.py** — Owns the hash-based loop detection algorithm. Does NOT own tool dispatch, session log appends, or UI notification.
- **stream_filters.py** — Owns `TTSContentFilter` (code-fence tracking) and `ThinkTagAbsorber` (inline `<think>` reclassification). Does NOT own panel lifecycle, raw log buffers, or full-text TTS cleanup (`tts_parser.py`).
- **streaming.py** — Owns panel lifecycle and chunk batching. Does NOT own content filtering (delegates to `stream_filters.py`).
- **session_log.py** — Owns typed event storage and the `to_request()` projection pipeline (`_project → _stamp → _auto_frame → trim → _cleanup`). Does NOT own the trimming algorithm itself (`history.py`).
- **prompt_builder.py** — Owns loading prompt files and fallback constants. Does NOT own prompt text authoring — edit `.citrine/prompts/*.md` files, not Python code.
- **tool_parser.py** — Owns all tool-call input validation: `sanitize_json_arguments()` for JSON and `extract_xml_tools()` for XML. Does NOT own tool dispatch.
- **tool_executor.py** — Owns the tool registry and workspace sandbox. Session state mutations go through `bind_session()` exclusively — never assign `session_id` or `session_dir` directly.
- **memory_scribe.py** — Owns session filesystem layout, turn writes, and tool result archival (`archive_if_large`). Does NOT own session log events or context trimming.
- **main.py** — Owns TUI lifecycle, wiring, and session transitions. Does NOT own agent logic, prompt assembly, or LLM request construction. Exit summarization is delegated to `session_summarizer.py`.
- **session_summarizer.py** — Owns the exit-time LLM summarization pipeline. Does NOT own writing the summary file or UI updates.
- **bridge.py** — Owns thread-safe UI updates via `_invoke()`, work group lifecycle (private `_begin/_end_work_group`), and turn presentation logic (`prepare_turn`/`present_turn_response`). The agent calls semantic methods; the bridge decides how to render. Does NOT own widget implementations (`src/ui/widgets/`), agent logic, or tool execution.
- **messages.py** — Owns all chat timeline widgets (`UserMessage`, `AgentMessage`, `ThinkingMessage`, `SystemMessage`, `TurnHeader`, `ToolTerminalWidget`), and the streaming lifecycle (`append_chunk`/`_flush`/`finalize_stream`). Does NOT own work group container (`work_group.py`) or bridge orchestration (`bridge.py`).
- **work_group.py** — Owns the `WorkGroup` collapsible container: expand/collapse state, tool counting, `finalize()`, and `strip_last_agent_message()`. Does NOT own work group lifecycle (bridge.py manages open/close) or child widget types.

### Tool Sandboxing & Paths

- **File System Operations:** Do not manually sanitize paths (e.g., stripping bash escapes or converting to relative). `file_system_op` and `ToolExecutor` automatically handle bash-escaped spaces (`\`), convert absolute paths into workspace-relative paths, and strip redundant workspace folder names. Do not hallucinate nested workspace folders.

### Workspace Indexing

- **`FILE_TREE.md`:** This file automatically excludes `AGENTS.md` to prevent duplicate system instructions from confusing the context window.

**Rule:** If you need logic that a module's header says it "does NOT own," put it in the module that *does* own it — or create a new module with its own boundary header. Do not inline cross-concern logic to avoid adding a dependency.

</architecture_guardrails>
