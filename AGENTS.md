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
</documentation_pointers>

<feature_development>

## ADDING NEW FEATURES

1. **Incremental Delivery:** Build features incrementally. Write the core logic, test it, and iterate before expanding to multiple files.
2. **Tool Creation:** All new tools must use the `@toolbox.tool()` decorator from `src.tools.tool_executor`. Use explicit Pydantic-compatible type annotations (e.g., `Annotated[str, Field(...)]`) so `CitrineToolBox` can enforce strict schema validation.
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
2. **Execution:** Run the harness with a supported model: `PYTHONPATH=. .venv/bin/python evals/run_evals.py <model_name>`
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
- **No blocking in the event loop (CRITICAL):** Keep Textual's async event loop fully unblocked at all times. Background threads must route UI updates through `src/ui/bridge.py` using `self.ui._invoke()`. Wrap heavy I/O (like file writes) in `asyncio.to_thread()` or `@work(thread=True)`.

### History Management

- **`chat_history` is the single source of truth.** `request_messages` is rebuilt from `chat_history` every iteration in `run_loop`. Maintain `chat_history` as the exclusive state record. Any additions to `request_messages` must be simultaneously appended to `chat_history` (except for ephemeral system notices).

### Dead Code

- **Delete dead code entirely.** If a function has no callers, remove it completely since Git preserves history. Ensure the codebase remains clean of commented-out code blocks or "currently disabled" features.

### Module Boundaries (Separation of Concerns)

Every core module has a purpose header with explicit `# Owns:` and `# Does NOT own:` boundary markers. **Read the header before modifying a file.** These are the authoritative contracts:

| Module | Owns | Does NOT Own |
|---|---|---|
| **agent_loop.py** | ReAct iteration cycle | turn setup, stagnation detection, JSON argument sanitization, stream filtering, UI orchestration |
| **tool_observer.py** | `UIToolObserver` & `NullToolObserver`, special-tool UI rendering | tool dispatch, protocol definitions, widget implementations |
| **turn_bootstrap.py** | Pre-loop setup (dir creation, tool replay, prompt assembly) | iteration loop, session state binding |
| **stagnation.py** | Hash-based loop detection | tool dispatch, log appends, UI notification |
| **stream_filters.py** | `TTSContentFilter`, `ThinkTagAbsorber` | panel lifecycle, raw buffers, full-text TTS cleanup |
| **streaming.py** | Panel lifecycle, chunk batching | content filtering |
| **session_log.py** | Typed event storage, `to_request()` projection pipeline | trimming algorithm itself |
| **prompt_builder.py** | Loading prompt files and fallback constants | prompt text authoring |
| **tool_parser.py** | Tool-call input validation (`sanitize_json_arguments`, `extract_xml_tools`) | tool dispatch |
| **tool_executor.py** | Tool registry, workspace sandbox | Direct session mutations |
| **memory_scribe.py** | Session filesystem layout, turn writes, tool result archival | session log events, context trimming |
| **main.py** | TUI lifecycle, wiring, session transitions | agent logic, prompt assembly, request construction, exit summarization |
| **session_summarizer.py**| Exit-time LLM summarization pipeline | writing summary file, UI updates |
| **bridge.py** | Thread-safe UI updates, work group lifecycle, turn presentation | widget implementations, agent logic, tool execution |
| **messages.py** | Chat timeline widgets, streaming lifecycle | work group container, bridge orchestration |
| **work_group.py** | Collapsible container (expand/collapse, tool counting) | work group lifecycle, child widget types |
| **background_agent.py** | Shared KernelAdapter setup and tool-call extraction for background agents | Active ReAct agent loops, prompt assembly, or concrete tool schemas |
| **dream_loop.py** | Reading raw session logs, Librarian routine, writing markdown pointer stubs | Daemon orchestration, sleep loops (daemon.py), session directory layouts (memory_scribe.py) |
| **history.py** | Context window budget management (hollowing and dropping messages) and token estimation | The active message timeline (session_log.py), persistent session writes, per-turn streaming truncation |
| **interfaces.py** | AgentUIBridge Protocol, ToolExecutionObserver Protocol | Widget implementations or Textual internals, agent logic or tool dispatch |
| **wiki_loop.py** | Scanning the repository, synthesizing global repository context | Reading conversational session logs, daemon sleep and trigger orchestration |
| **paths.py** | INSTALL_DIR resolved path | The user's workspace root, runtime configuration |
| **workspace.py** | Creation of `.citrine/` directory, `FILE_TREE.md` generation, copying default prompt configs | Session states or active turn directories, TUI mounting or styling |
| **workspace_manifest.py** | Parsing and validating workspace.yaml, typed accessors | Tool registration/dispatch, skill file loading/unlocking, global config |
| **daemon.py** | Polling interval orchestration for background tasks, timeout and trigger logic | Filesystem I/O or directory state mutations, artifact synthesis or file stub generation |
| **kernel_adapter.py** | Normalizing backend API differences, wrapping LiteLLM stream iteration | System prompt assembly, context trimming or token budget enforcement, extracting tool calls |
| **database.py** | SQLite connection lifecycle, table schemas, raw SQL execution | Business logic for indexed files, embedding generation, memory markdown layouts |
| **semantic_search.py** | AST-based code chunking, generating vector embeddings, executing similarity searches | SQLite connection internals, injecting context into ReAct turns |
| **theme.py** | Raw palette constants, semantic role aliases, status_color() and phase_style() helpers | TCSS stylesheet, widget composition or layout |
| **memory_status_mixin.py** | Memory status polling interval, filesystem I/O for MEMORY.md, pushing stats to panel | Widget layout or rendering, session state or agent logic |
| **murmur_mixin.py** | Murmur timer lifecycle, text rendering to the status bar | StatusBar widget, agent state or session management |
| **session_mixin.py** | Disk-to-timeline re-rendering for session restore, MemoryScribe re-initialization | SessionPanel widget or click dispatch, SessionLog serialization, agent logic |
| **agent_panel.py** | AgentStatePanel widget layout, visual rendering of sidebar sections | Filesystem I/O for memory stats, agent logic or session state, theme tokens |
| **banner.py** | WelcomeBanner widget, dashboard layout | Runtime agent state, theme tokens |
| **history_input.py** | HistoryInput widget, file-backed history persistence | Prompt bar layout, agent dispatch or session management |
| **session_panel.py** | SessionPanel widget, click-to-load dispatch, SessionSelected message | Session loading logic, memory scribe or filesystem layout |
| **slash_hints.py** | SlashHints widget, fuzzy-match dropdown, command filtering | Slash command definitions or dispatch, prompt bar layout |
| **status_bar.py** | StatusBar widget, animated spinner, model name pill rendering | Phase-to-color mapping, agent logic or status mutation |

### Tool Sandboxing & Paths

- **File System Operations:** Do not manually sanitize paths (e.g., stripping bash escapes or converting to relative). `file_system_op` and `ToolExecutor` automatically handle bash-escaped spaces (`\`), convert absolute paths into workspace-relative paths, and strip redundant workspace folder names. Do not hallucinate nested workspace folders.

### Workspace Indexing

- **`FILE_TREE.md`:** This file automatically excludes `AGENTS.md` to prevent duplicate system instructions from confusing the context window.

**Rule:** If you need logic that a module's header says it "does NOT own," put it in the module that *does* own it — or create a new module with its own boundary header. Do not inline cross-concern logic to avoid adding a dependency.

</architecture_guardrails>
