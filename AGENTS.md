---
---
<project_identity>

# Citrine: Agentic Rulebook

**Target:** AI Coding Agents (like yourself) modifying the Citrine repository.
**Framework:** Textual (Async TUI), FastAPI + React (Web UI), LiteLLM.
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

- **Prompting Conventions:** [`docs/PROMPT_ARCHITECTURE.md`](docs/PROMPT_ARCHITECTURE.md) (Read for "Less is More" and XML boundary constraints)
- **ReAct Loop & Streaming:** [`docs/REACT_LOOP.md`](docs/REACT_LOOP.md) (Read for the execution pipeline, stuck-agent recovery, and UI bridge)
- **UI Conventions:** [`docs/UI_CONVENTIONS.md`](docs/UI_CONVENTIONS.md) (Read before touching any widgets in `src/ui/`)
- **Web Architecture:** [`docs/WEB_ARCHITECTURE.md`](docs/WEB_ARCHITECTURE.md) (Read before modifying `web/` or the WebSocket event bridge)
- **Memory Architecture:** [`docs/MEMORY_SYSTEM.md`](docs/MEMORY_SYSTEM.md) (Read for the session timeline, FTS5 search, and exit-time consolidation)
- **Tool Registry (CitrineToolBox):** [`docs/TOOL_SYSTEM.md`](docs/TOOL_SYSTEM.md) (Read before modifying tool definitions or the dispatch pipeline)
- **Kernel & Telemetry:** [`docs/KERNEL.md`](docs/KERNEL.md) (Read for LiteLLM adapters and metric emissions)
- **Configuration Engine:** [`docs/CONFIG.md`](docs/CONFIG.md) (Read for runtime config overrides and validation)
- **TTS Engine:** [`docs/TTS_CONVENTIONS.md`](docs/TTS_CONVENTIONS.md) (Read for text-to-speech routing)
- **STT Engine:** [`docs/STT_ENGINE.md`](docs/STT_ENGINE.md) (Read for Whisper speech-to-text integration, daemon isolation, and push-to-talk IPC flow)
</documentation_pointers>

<feature_development>

## ADDING NEW FEATURES

1. **Incremental Delivery:** Build features incrementally. Write the core logic, test it, and iterate before expanding to multiple files.
2. **Tool Creation:** All new tools must use the `@toolbox.tool()` decorator from [`src.tools.tool_executor`](src/tools/tool_executor.py). Use explicit Pydantic-compatible type annotations (e.g., `Annotated[str, Field(...)]`) so `CitrineToolBox` can enforce strict schema validation.
</feature_development>

<refactoring_rules>

## HANDLING REFACTORS

1. **Preserve the API:** When refactoring core modules (`kernel_adapter.py`, `agent_loop.py`), ensure external method signatures remain identical unless explicitly requested by the user.
2. **Prompt Refactoring:** If refactoring `.citrine/prompts/*.md`, you MUST explicitly isolate boundaries into `<success_criteria>` and `<failure_conditions>` tags. Try to use Affirmative Redirection when writing success criteria, though negative framing is perfectly acceptable in failure conditions.
3. **Verify Execution:** Run the TUI (`python main.py`) or web server (`python -m web`) after a major refactor to verify the UI event loop isn't frozen or crashing on startup.
</refactoring_rules>

<empirical_verification>

## EMPIRICAL VERIFICATION PROTOCOL (BEFORE-AND-AFTER PROOF)

Do not trust claims, documentation, or optimistic assumptions. Every bug fix, security patch, performance optimization, or structural refactor MUST follow a strict empirical methodology:

1. **The Documentation is Compromised:**
   - Assume docstrings, inline comments, commit messages, and variable names may be outdated, hallucinated, or actively misleading.
   - Base understanding strictly on the raw execution path, state mutations, and structural logic of the code itself.
   - If the code and the comments disagree, treat comments as unverified claims; the code's execution path is the only ground truth.

2. **Empirical Before-and-After Proof:**
   - **Reproduce First (Before):** Before applying a fix, isolate and empirically demonstrate the flaw with an exact reproduction script, trace, or failing test. Document the exact failure output and state violation.
   - **Verify Resolution (After):** After applying the fix, execute the exact same workload to prove the failure condition is eliminated and that invariants are upheld.
   - **Full Suite Regression Protection:** Run the complete test suite (`pytest tests/`) and repository linters (`ruff check`) to ensure changes do not introduce collateral regressions or break test mocks. Never declare a task complete based on a single isolated subtest.

3. **Constructive Opposition & Stress-Testing:**
   - Attack edge cases, unhandled state transitions, race conditions, sandbox escape vectors, prompt injection boundaries, wire protocol invariants, and abort safety (cancellation and exception cleanup in `try/finally`) before considering any fix complete.
</empirical_verification>

<testing_protocol>

## CREATING UNIT TESTS

1. **Framework:** Use `pytest`.
2. **Location:** Place tests in the `tests/` directory mirroring the `src/` structure (e.g., `tests/ui/test_bridge.py`).
3. **Mocking:** Heavily mock LLM network calls (e.g., `litellm.acompletion`) and filesystem writes. Mock all external network interactions during unit tests.
4. **Execution:** Verify your tests by running `pytest tests/<target_file>` before considering the testing task complete.

## AGENT EVALUATIONS (LLM-as-a-Judge)

When modifying the core `ReActAgent` loop, `PromptMiddleware`, or the system prompts, you must verify that the underlying LLM can still successfully follow tool schemas without context collapse.

1. **Harness:** Use the test harness at [`evals/run_evals.py`](evals/run_evals.py) to test models against real tasks.
2. **Execution:** Run the harness with a supported model: `PYTHONPATH=. .venv/bin/python evals/run_evals.py <model_name>`
3. **Mock Constraints:** The test harness utilizes a `MockUI` and `MockScribe`. Keep their synchronous stub methods strictly synchronous, as `agent_loop.py` often calls them synchronously, which will silently swallow coroutines and result in an empty test trace.
</testing_protocol>

<commit_protocol>

## USER TESTING BEFORE COMMITS

- **User Verification Required:** Never commit changes prematurely. Always give the user the opportunity to manually run, test, and verify the behavior of changes in their local environment before creating Git commits. Do not execute commits until the user has evaluated the changes and explicitly approved committing.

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

- **Single source of truth:** All per-message token estimation MUST go through [`src/utils/llm_utils.estimate_tokens()`](src/utils/llm_utils.py). Route all per-message token estimation exclusively through this utility instead of importing `tiktoken`, calling `litellm.token_counter()` for per-message estimates, or inlining your own `len // N` heuristic. The one exception is `kernel_adapter.py`, which uses `litellm.token_counter(messages=...)` for full-payload telemetry.

### Context Management

- **One function, two phases:** Context window management is handled by `history.manage_context_budget()`. Maintain all context window management strictly within this existing two-phase function (hollow old tool results $\to$ drop oldest messages). If the logic needs to change, modify this existing function.
- **Maintain tool invariants & atomic group eviction:** The OpenAI-compatible API requires every `tool_call` in an assistant message to have a matching `tool` response. Phase 1 hollows content, Phase 2 drops messages — but both preserve this invariant. In Phase 2, dropping an assistant message with `tool_calls` must atomically drop all of its child `tool` messages; conversely, dropping a `tool` message must evict its parent assistant and all sibling tool messages together as an indivisible unit to prevent orphaned tool responses or dangling call IDs from triggering 400 Bad Request errors.

### XML Boundaries

- **Static tags only:** Tool results use `<tool_result>` / `</tool_result>`. System notices use `<system_notice>` / `</system_notice>`. Compressed history contexts use `<evicted_history>` / `</evicted_history>`. Statically injected memory documents use `<context_document>` / `</context_document>`. Use strictly static XML tag names for all structural boundaries. Static tags improve model pattern recognition across iterations.

### Terminal Contracts & Think Channels

- **The `final_answer` Attractor:** Enforce the use of the `final_answer` tool for all terminal responses. Small reasoning models (like DeepSeek R1 or QwQ) will often compose their entire final answer inside a `<think>` block and stop generating. The explicit JSON schema of the `final_answer` tool acts as a structural "format attractor" that successfully pulls them out of the think channel.
- **Think Lobotomy on Recovery:** When the agent exhausts its budget or gets stranded in a pure-thought loop, the recovery turn MUST explicitly pass `think=False` to the backend (via [`KernelAdapter`](src/kernel/kernel_adapter.py)). This forcibly disables the think channel for one turn, preventing the model from burying its apology inside another `<think>` block and getting stuck forever.

### Main.py Discipline

- **Extract, don't expand:** [`main.py`](main.py) (`CitrineOS`) should stay lean. Feature logic is encapsulated into dedicated composition controllers under [`src/ui/controllers/`](src/ui/controllers/) (`self.sessions`, `self.memory_status`, `self.murmurs`, `self.stt`) attached to `CitrineOS`. The app class itself inherits only from `UIBridgeMixin` (the thread-safety boundary) and `MessageHandlersMixin` (the Textual message router).
- **Worker thread for the agent loop (CRITICAL):** `run_orchestrator_turn` runs inside a `@work(exclusive=True, thread=True)` worker — a real OS thread, NOT an async task on the event loop. All UI mutations from the worker MUST go through [`src/ui/bridge.py`](src/ui/bridge.py) using `self.ui._invoke()`, which detects the worker thread and marshals via `call_from_thread()`. Never mutate widgets, reactives, or DOM directly from the worker thread.

### History Management

- **`chat_history` is the single source of truth.** `request_messages` is rebuilt from `chat_history` every iteration in `run_loop`. Maintain `chat_history` as the exclusive state record. Any additions to `request_messages` must be simultaneously appended to `chat_history` (except for ephemeral system notices).

### Dead Code

- **Delete dead code entirely.** If a function has no callers, remove it completely since Git preserves history. Ensure the codebase remains clean of commented-out code blocks or "currently disabled" features.

### Module Boundaries (Separation of Concerns)

Keep modules cohesive: one clear purpose per file, stated in its one-line `# Purpose:` header. If logic belongs to another module's concern, put it there rather than inlining cross-concern logic to avoid adding a dependency.

### Tool Sandboxing & Paths

- **File System Operations:** Do not manually sanitize paths (e.g., stripping bash escapes or converting to relative). `read_file`, `write_file`, and `ToolExecutor` automatically handle bash-escaped spaces (`\`), convert absolute paths into workspace-relative paths, and strip redundant workspace folder names. Do not hallucinate nested workspace folders.
- **Read-Only System Rules & Symlink Canonicalization:** Agents must never overwrite or mutate [`AGENTS.md`](AGENTS.md). File operation tools strictly enforce read-only access on project rules. All path guards (`_is_read_only`, `_is_system_prompt`) resolve symlink targets (`Path.resolve()`) to evaluate their physical targets, preventing symlink aliasing bypasses. Out-of-workspace escapes strictly raise `ValueError` path traversal rejections.
- **Outbound Web & SSRF Protection:** Network tools (`read_urls`) strictly enforce an HTTP/HTTPS scheme allowlist, resolve DNS before connecting to block loopback (`127.0.0.0/8`, `::1`), private RFC1918, link-local, and cloud metadata (`169.254.169.254`, `metadata.google.internal`), and validate every redirect hop via `SafeRedirectHandler`.
- **Sensitive Environment Scrubbing:** Child execution environments (`get_sanitized_env()`) strip variables matching `TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `AUTH`, `URL`, `URI`, `ENDPOINT`, `CONNECTION` (while preserving TLS trust chains like `CURL_CA_BUNDLE`).

### Audio & Daemon Isolation

- **Subprocess & Thread Isolation:** Keep heavy ML audio inference isolated from the Textual async event loop. Speech-to-Text inference runs in a standalone daemon process communicating via JSON IPC over a Unix domain socket ([`src/audio/stt_server.py`](src/audio/stt_server.py)). TTS speech generation runs in background worker threads or streaming generators ([`src/audio/tts_engine.py`](src/audio/tts_engine.py)), preventing C extension execution or GIL contention from freezing the UI.

### Web Subsystem Discipline

- **Preserve the AgentUIBridge Protocol:** [`web/`](web/) lives at the workspace root outside `src/` to respect `import-linter` architecture boundaries. It integrates with Citrine exclusively via `WebUIBridge(AgentUIBridge)` and `WebSession`. Never import internal Textual TUI widgets into `web/` or mutate agent state directly outside the bridge abstraction.
- **CSWSH Defense:** The WebSocket `/ws` handshake must validate incoming `Origin` headers against `localhost`, `127.0.0.1`, `[::1]`, and `citrine_config.web.allowed_origins`, rejecting unauthorized origins immediately with close code `1008` (Policy Violation).

### Human-in-the-Loop Approval Gate

- **Gated tools require explicit approval:** Tools in `ReActAgent._GATED_TOOLS` (`run_bash_command`, `run_python_snippet`), `ReActAgent._FILE_EDIT_TOOLS` (`write_file`, `multi_edit`, when `config.agent.gate_file_edits` is enabled), and external MCP tools (when `config.agent.gate_mcp_tools` is enabled) suspend execution and surface an approval card via the `AgentUIBridge` protocol before dispatch. File edits generate a unified diff preview via `preview_file_operation()`. The TUI adapter auto-approves; the Web adapter blocks on an `asyncio.Event` until the frontend sends an `approval_response`.
- **Unified Tool Card UI:** In the Web UI, approval cards are integrated directly into their respective `WorkGroup` / `ToolTerminal` blocks (`ToolBlock.approval`) rather than floating as detached standalone components.
- **Preserve tool invariants on rejection:** When the user rejects a gated tool, a `[TOOL SKIPPED]` stub must be recorded as the tool result to maintain the OpenAI-compatible tool_call/tool response pairing. Never silently drop a rejected tool call.
- **Fail-Secure Gate Semantics:** The agent loop requires affirmative approval (`decision == "approve"`), treating any unrecognized or missing decision string as a rejection. `WebUIBridge` rejects resolving unrequested `tool_call_id` keys (`ValueError`) to prevent race pre-seeding.
- **Abort safety:** `wait_for_approval` must clean up `_pending_approvals` and `_approval_decisions` dicts in a `try/finally` block so that turn cancellation does not leak dangling entries.

### Workspace Indexing

- **`FILE_TREE.md`:** This file includes `AGENTS.md` so the agent can discover and read its operational rulebook, while `file_ops.py`'s `_is_read_only` guard strictly enforces rule immutability against writes.

**Rule:** If you need logic that a module's header says it "does NOT own," put it in the module that *does* own it — or create a new module with its own boundary header. Do not inline cross-concern logic to avoid adding a dependency.

</architecture_guardrails>
