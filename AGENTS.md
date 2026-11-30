---
---
<project_identity>

# Citrine: Agentic Rulebook

**Target:** AI Coding Agents modifying Citrine.
**Framework:** Textual (TUI), FastAPI + React (Web), LiteLLM.
**Core Principle:** Codebase first, docs second. The code is the source of truth as docs may be outdated.
</project_identity>

<workspace_skills>

## WORKSPACE SKILLS (MANDATORY USE)

Agents MUST proactively read and apply these skills from `.agents/skills/` (or `.kiro/skills/`):

- `code-structure`: **MANDATORY** when designing new features, adding workflows that share mechanics, or deciding what belongs in services vs orchestration. Enforces two-layer separation (orchestration decides *when/why*, service layer handles reusable *how*).
- `code-structure-cleanup`: **MANDATORY** after every feature, bugfix, or functional change. Run immediately once code works to eliminate duplicate mechanics, enforce SSOT routing, and synchronize `AGENTS.md`.
- `new-feature`: **MANDATORY** at task initiation. Start in an isolated Git worktree branched from origin/main.
- `unslop`: **MANDATORY** before committing or submitting text. Cut AI tells from commit messages, PR descriptions, docs, and code comments.
- `humanizer`: **MANDATORY** for `/docs`. Enforces direct, punchy, senior-engineer tone. Strip AI-isms, academic fluff, and excessive passive voice.
- `code-intelligence`: Navigation, structural analysis, surgical edits, syntax validation (`check_syntax`), and symbol graphs (`get_symbol_graph`).
- `version-control`: Git ops.
- `terminal-ops`: Bash ops.
</workspace_skills>

<documentation_pointers>

## ARCHITECTURE POINTERS

Citrine is codebase-first, docs-second. The active code is the source of truth; docs may be outdated or trailing recent changes. Always inspect live execution paths and tests before relying on documentation.

Read these before modifying subsystems:

- **Performance:** `docs/ops/performance_audit.md` (Streaming benchmarks & CI gates)
- **Prompting:** `docs/core/prompt_architecture.md` (XML boundaries)
- **ReAct Loop:** `docs/core/react_loop.md`
- **UI:** `docs/ui/ui_conventions.md` & `docs/ui/web_architecture.md`
- **Memory:** `docs/core/memory_system.md`
- **Tools:** `docs/tools/tool_system.md`
- **LLM/Config:** `docs/ops/config.md`
- **Audio:** `docs/audio/tts_conventions.md` & `docs/audio/stt_engine.md`
</documentation_pointers>

<development_rules>

## CORE DEVELOPMENT & REFACTORING

1. **Tool Creation:** Use `@toolbox.tool()` from `src.tools.registry` with Pydantic-compatible type annotations.
2. **API Stability:** Preserve external signatures in core modules (`llm_adapter.py`, `agent_loop.py`). Dispatch logic lives in `tool_dispatcher.py` (`ToolDispatcher`) and recovery nudge generation in `turn_recovery.py`: both are core modules whose contracts must not break.
3. **Prompts:** Isolate boundaries into `<success_criteria>` and `<failure_conditions>`.
4. **Testing:** `pytest` mirroring `src/`. Heavily mock LLM/Network/FS.
5. **Evals:** Test core loop changes via `evals/run_evals.py <model>`. Keep `MockUI`/`MockScribe` stubs strictly synchronous.
6. **Commits:** NEVER commit prematurely. Wait for user verification. Use Conventional Commits. Body must explain *why* and *impact*.
7. **Skill Mandates:** Always invoke `code-structure` during design, run `code-structure-cleanup` post-implementation to keep services clean and update `AGENTS.md`, and apply `unslop` before committing.
8. **Documentation Hierarchy:** Follow four distinct layers:
   - **File Purpose Headers:** Every source file begins with a header comment (`# Purpose:` / `// Purpose:`). Any file acting as a Single Source of Truth (SSOT) MUST explicitly declare its SSOT authority, scope, and canonical contracts in its purpose header.
   - **Type Hints:** Explicit `typing` annotations for all signatures and data flow.
   - **Docstrings (PEP 257 / Google Style):** Document caller contracts on modules, classes, functions, and tools using imperative summaries, `Args:`, `Returns:`, and `Raises:`.
   - **Inline Comments:** Use comments (`#`) strictly to explain internal intent, edge cases, trade-offs, and workarounds. Never restate syntax.
</development_rules>

<empirical_verification>

## EMPIRICAL VERIFICATION PROTOCOL

1. **Code > Comments & Docs:** Citrine is codebase-first, docs-second. The code is the source of truth as documentation may be outdated. Trust execution paths and tests over written documentation.
2. **Before-and-After Proof:** Prove flaws exist with a trace/test before fixing. Execute exact same workload after fixing.
3. **Regression:** Run `pytest tests/` and `ruff check`. Attack edge cases and abort safety (`try/finally`).
</empirical_verification>

<architecture_guardrails>

## ARCHITECTURAL GUARDRAILS

- **Tokens:** Route per-message token estimation via `src/utils/llm_utils.estimate_tokens()` (except LLM telemetry).
- **Context:** Use `history.manage_context_budget()`. Phase 2 pins the system prompt, the first user message, and the active turn's latest user message (`last_user_idx`), evicting the older Turn 1 anchor only when all intermediate messages are exhausted and budget is still exceeded. Eviction summaries are recorded in chronological order. Evicting tool calls MUST atomically drop the assistant call and all sibling tool responses to prevent 400 Bad Request errors.
- **XML Boundaries:** Use strictly static tags (`<tool_result>`, `<system_notice>`, `<evicted_history>`, `<context_document>`).
- **Think Channel:** Use the `final_answer` tool for terminal responses. Recovery turns MUST pass `think=False` to the backend to lobotomy pure-thought loops. An empty `final_answer` MUST be rejected with `[TOOL ERROR]` and counted via `TurnBudget.record_strand_and_check_terminal()`; successful tools call `reset_strand()`.
- **Threading:** Agent loop runs in a worker thread. UI mutations post typed messages via `AgentUIBridge`.
- **State:** `chat_history` is the single source of truth.
- **Module Boundaries:** One purpose per file. Don't inline cross-concern logic.
- **Dead Code:** Delete dead code entirely. No commented-out features.
- **Sandboxing:** `WorkspaceContext` handles bash-escapes and workspace-relative paths. Network tools restrict loops/SSRF and validate redirects. Env vars strip secrets. `AGENTS.md` must be kept updated by agents whenever architecture rules, SSOTs, or contracts change.
- **Audio:** STT is isolated in a daemon (`stt_server.py`). TTS uses background threads.
- **Web UI & Widgets:** Web integrates via `WebUIBridge`. Websocket `/ws` strictly validates `Origin`. Frontend `chunk` events MUST route through `ChunkBatcher` (one flush per animation frame; flush before any non-chunk event). Markdown components (`AgentMessage`, `StreamingAgentBlock`) and prior turn rows in `ChatTimeline` MUST be memoized to prevent iframe unmounting during active streaming. Code block language classification and visual widget promotion route strictly through `widgetMatcher`. Sandboxed widget iframes (`InteractiveWidget`) require 8px deadband hysteresis, debounced `ResizeObserver` (120ms), universal tabular numbers (`tabular-nums`), and strict container containment to eliminate subpixel jitter loops and layout overflow. Streaming benchmarks in `src/web/frontend/tests/browser/` are hard CI gates.
- **Gated Tools:** `GATED_TOOLS` and `FILE_EDIT_TOOLS` block execution via `request_and_wait_approval()`. Decisions return canonical `ApprovalDecision`. Rejections return `[TOOL SKIPPED]`. User argument modifications re-wrap `call_tool` payloads, re-resolve targets, and update the active turn in-memory and on-disk. Use `try/finally` to clean up dangling pending decisions.
</architecture_guardrails>

<single_sources_of_truth>

## SINGLE SOURCES OF TRUTH (SSOT)

Citrine is codebase first, docs second. Every SSOT listed below is explicitly declared in the `# Purpose:` (or `// Purpose:`) header of its corresponding file. When modifying, creating, or extending an SSOT, always declare it in the file header and keep this central index synchronized.

- **Codebase as SSOT:** This project is codebase first, docs second. The active code is the source of truth as docs may be outdated. When documentation conflicts with actual code, follow the code.
- **Session State (`20668d2`, `c4b4a72`):** `SessionLog.chat_history` is the sole source of truth for turns and tool events; `SessionLog.latest_turn` is the sole authority for active and latest turn index calculation across agent loops, probes, and memory consumers; `SessionLog.approx_tokens` is the sole authority for event token estimation. `request_messages` is always derived on demand.
- **Disk Persistence (`3d04416`, `467fbe7`, `8b1d31b`):** `src.memory.session_store` is the sole authority for session disk persistence, session ID generation and same-second collision avoidance (`generate_session_id(is_taken=...)`; callers supply the "taken" predicate, never their own retry), safe session directory validation (`resolve_safe_session_dir`), metadata queries (`list_disk_sessions`), session deletion (`delete_disk_session`), title formatting and caching (`format_session_title`, `set_session_title`, `_SESSION_TITLE_CACHE`), relative time calculations, and presentation snapshot caching. Built-in session tools (`list_past_sessions`, `read_past_session`) route through `list_disk_sessions` and `resolve_safe_session_dir`. Web consumers access it through the `src.web.session_store` façade, which re-exports the canonical symbols and adds web-specific helpers (`list_sessions`, `load_session_history`, `rollback_session`, `delete_session`, `generate_session_id`, `format_session_title`, `set_session_title`, `resolve_undo_target`). TUI accesses `src.memory.session_store` directly. `SessionMetadata`, `PersistedEvent` (`tool_calls: list[ToolCall] | None`), and `PersistedSessionHistory` define strict schemas; `migrate_persisted_events()` is the sole normalizer for legacy v1 flat lists and v2 envelopes.
- **Turn Search & SQLite FTS5 (`src.memory.database`):** `DatabaseManager.search_turns()` and `sanitize_fts5_query()` are the sole authorities for FTS5 full-text indexing, query token sanitization, and structured turn search returns (`SessionSearchResult`, `TurnSearchResult`) across agent tools and memory systems.
- **Memory & Git Sync (`7aba8ea`):** `MemoryScribe.sync_memory_file()` is the sole authority for `.citrine/memory/` layout, `MEMORY.md` index generation, and Git auto-commits.
- **Turn Rollback & Scrubbing (`2073c31`):** `src.memory.rollback.rollback_turn_state()` is the sole engine for Git checkpoint restoration, turn pruning, and history reserialization; `src.memory.rollback.resolve_undo_target()` is the sole resolver for rollback turn target numbers across TUI and Web; `src.memory.memory_scribe` (`MemoryScribe.clear_scratchpad()`, `clear_scratchpad()`) owns scratchpad scrubbing; `src.memory.paths.get_scratchpad_path()` is the sole resolver for `scratchpad.md` across MemoryScribe, TUI, and Web.
- **Tool Schemas & Dispatch (`5ce3d6b`, `0c978bd`, `32c557a`):** `registry.get_litellm_tools()` emits only baseline tools + `call_tool`. `ToolRegistry` owns per-session `unlocked_tools`, `discovered_skills`, and out-of-band `_pinned_unlocked_tools` preserved across `replay_tool_unlocks()`. `ToolCall` and `SanitizedToolCall` govern wire format payloads. `ToolExecutionResult` is the sole dataclass contract emitted by tool dispatch and consumed by `ToolResultFormatter` and `SessionLog`. Skill playbooks define schemas via markdown; dynamic tools execute strictly via `call_tool`.
- **Argument Deserialization (`50007df`):** `tool_parser.sanitize_json_arguments()` is the sole deserializer for tool calls; `tool_parser.unwrap_tool_call()` is the sole unwrapper for `call_tool` invocations and guarantees a dictionary arguments return even when `arguments` is `null` or non-dict JSON.
- **Skill Manifest & Resolution (`daac088`):** `src.core.workspace_manifest` is the sole resolver for skill file paths (`resolve_skill_file()`), `SKILL.md` frontmatter tool policy parsing (`parse_skill_allowed_tools()`), and declared allowed tools (`get_skill_allowed_tools()`) across TUI, CLI, and Web.
- **Diffs & File Edits (`7aba8ea`):** `file_ops` (`apply_edits_to_content()`, `generate_unified_diff()`) unifies simulation across HITL previews and disk writes.
- **Path Resolution (`3e43d66`):** Canonical workspace paths, subdirectories (`.citrine/`, `sessions/`, `logs/`, `memory/`, `turns/`, `cache/`, `citrine_memory.db`), and directory ignore/protection sets (`IGNORED_PARTS`, `PROTECTED_READ_ONLY_DIRS`) route strictly through `src.core.paths` (`INSTALL_DIR`, `WORKSPACE_ROOT`, `CITRINE_SUBDIR`, `get_citrine_dir()`, `get_sessions_dir()`, `get_session_dir()`, `get_logs_dir()`, `get_memory_dir()`, `get_db_path()`, `get_turns_dir()`, `get_cache_dir()`).
- **Workspace Lifecycle & Indexing (`src.core.workspace`):** `WorkspaceManager.initialize_workspace()` and `initialize_workspace()` are the sole authorities for canonical one-shot workspace filesystem bootstrap, critical system file restoration (`ensure_critical_system_files`), local file-tree generation (`generate_local_index`), and master registry updates (`update_master_index`) across TUI startup, Web lifespan, and fallback session bootstrap.
- **OpenRouter Model Discovery & Reasoning (`src.core.openrouter_models`):** `fetch_openrouter_models()`, `find_openrouter_model()`, `load_cached_openrouter_models(allow_expired=...)`, and `get_default_openrouter_models()` are the sole authorities for fetching, caching (24h TTL enforced across in-memory and `.citrine/cache/` disk storage, with `allow_expired=True` fallback when offline), and extracting reasoning metadata (`OpenRouterReasoningSpec`) for OpenRouter models. `LLMAdapter` is the sole authority for translating model-level reasoning configurations into standardized OpenRouter payloads (`reasoning: {"effort": ..., "max_tokens": ..., "exclude": false}`), including mandatory reasoning fallback during stranded recovery turns.

- **Model & Backend Resolution (`88afdf1`, `1e17c25`):** `src.core.config` (`get_active_model()`, `get_active_backend()`, `get_active_context_window()`, `get_active_max_output_tokens()`, `get_model_limits()`, `resolve_backend_for_model()`, `apply_model_selection()`, `get_backend_config()`, `get_backends_config()`, `resolve_backend_base_url()`, `resolve_backend_api_key()`) is the sole resolver and state synchronizer for active model selection, backend deduction, context window limits, base URLs, and reasoning parameters across TUI widgets, Web sessions, probes, and turn bootstrap. `ReActAgent.set_model()` synchronizes model identity and token limits across `citrine_model`, `context_window`, `max_output_tokens`, `stream_handler`, and `dispatcher`. `llm.config` is the sole source of truth for model identity and reasoning state (`citrine_model`, `reasoning_effort`, `enable_model_thinking`).
- **Command Dispatch (`2a8d7f8`):** `src.core.commands.COMMAND_REGISTRY`, `SUPPORTED_MODES`, `MODE_DESCRIPTIONS`, `resolve_mode()`, and `resolve_command()` define canonical slash commands, aliases, scoping (`CommandScope`), supported execution modes, mode descriptions, and action dispatch across TUI and Web.
- **Telemetry Probes (`440d010`):** `src.core.probes` is the sole provider of hardware, memory, murmur, Git status (`get_git_status`), and model telemetry across TUI controllers, Web endpoints, and turn bootstrap.
- **Audio Cache & Prewarm (`440d010`, `bc224d8`):** `src.audio.tts_engine` (`_TTS_CACHE`, `_tts_cache_key`, `_float_to_wav_bytes`, `prewarm_tts()`) owns synthesis caching, PCM WAV encoding, and pipeline prewarming across runtimes; `TTSStreamChunk` and `TTSChunkResult` govern streaming synthesis contracts.
- **TTS Normalization & Audio Filtering (`src.audio.tts_parser`, `src.audio.tts_filter`):** `src.audio.tts_parser.sanitize_text()` is the sole authority for TTS text normalization, markdown prosody cadence, symbol/number expansion, and code/extension pronunciation (`_FILE_EXTENSION_MAP`, `_expand_filenames()`); `src.audio.tts_filter.TTSContentFilter` is the sole streaming code fence filter.
- **Audio State & IPC (`d0962ce`, `20a2b72`):** `STTController.is_recording` owns voice recording state; `boot.is_stt_available()` owns dependency detection; `src.audio.stt_engine` (`STTIPCMessage`, `parse_stt_ipc_message()`, `format_stt_ipc_message()`) is the sole contract authority for STT daemon IPC.
- **Code Intelligence & AST Contracts (`5bccb4b`):** `src.intelligence` (`ASTSymbolGraph`, `SyntaxCheckResult`) is the sole provider of structured syntax verification and AST semantic symbol graphs; `code_ops` exposes `check_syntax` and `get_symbol_graph`.
- **WebSocket Protocol Contracts (`bf2ab0d`):** `src.web.schemas` is the sole authority for inbound client commands (`WSCommandMessage` discriminated union, `parse_client_message()`), outbound server broadcasts (`WSEventMessage`), and REST request models across `/ws` and `/api`.
- **Turn Quotas (`4072d96`, `573d7a1`):** `src/agents/turn_budget.TurnBudget` is the sole state machine for tool limits, iteration ceilings, stuck detection, and the stranded counter (`record_strand_and_check_terminal()`, `reset_strand()`).
- **Approval Gating & HITL Contracts (`4072d96`, `efa6f7e`):** `src.agents.hitl.ToolApprovalGate`, `is_gated_tool()`, and `get_tool_risk_level()` govern HITL gating. `ApprovalRequest` and `ApprovalDecision` are the sole contracts across UI bridges. Argument modifications (`decision.modified_args`) re-wrap `call_tool` payloads, re-resolve `target`, and sync in-place into `SessionLog.chat_history`.
- **Active Web Sessions (`6b72290`, `src/web/state.py`):** `src.web.state.ACTIVE_SESSIONS` owns live web connections; `src.web.security` owns origin validation and CSRF defenses.
- **Lifespan Scoping & Capability Fanout (`b94460f`):** `src.web.server.lifespan` coordinates server lifecycle, startup prewarming, and one-time workspace indexing dispatch (`state.WORKSPACE_INDEXED`); `src.web.api_router` fans out capability toggles across `ACTIVE_SESSIONS.values()`.
- **Generation Throughput (`0cc894b`):** `LLMAdapter.generate_stream()` is the sole calculator of the final `duration`, `total_duration`, `stream_duration`, and `tps`, including pre-buffered burst detection. Consumers report the telemetry packet's `tps`; only `StreamHandler`'s live in-flight gauge estimates rates itself.
- **Web Chunk Delivery (`5e6a1ad`):** `src/web/frontend/src/hooks/chunkBatcher.ts` (`ChunkBatcher`) is the sole path from WebSocket `chunk` events into `sessionReducer`; `useSocket` owns flush-before-non-chunk ordering and discard on abort or disconnect.
- **Web Widget Classification & Sandbox (`src/web/frontend/src/utils/widgetMatcher.ts`, `src/web/frontend/src/components/InteractiveWidget.tsx`):** `widgetMatcher` (`classifyWidget`, `isWidgetPre`, `isInteractiveWidget`, `isChartLanguage`) is the sole authority for code fence language parsing, AST child string extraction, and visual widget classification (`WidgetClassification`: `chart` | `interactive` | `none`) across `AgentMessage` and `StreamingAgentBlock`. `InteractiveWidget` is the sole authority for sandboxed iframe execution (`srcDoc`), theme variable injection (`--c-*`), height deadband stabilization (8px threshold), and fullscreen overlays.
- **Web Markdown Component Mapping (`src/web/frontend/src/utils/markdownComponents.tsx`):** `createMarkdownComponents`, `MARKDOWN_COMPONENTS_FINALIZED`, and `MARKDOWN_COMPONENTS_STREAMING` are the sole authorities for pre-computed, referentially stable ReactMarkdown component overrides (`table`, `pre`, `code`) across `AgentMessage` and `StreamingAgentBlock`.
- **Web Resource Store Factory (`src/web/frontend/src/hooks/createResourceCache.ts`):** `createResourceCache` is the sole authority for query deduplication, consumer refcounting, generation tracking, and AbortController lifecycle across shared resource hooks (`useModelsCache`, `useSessionsCache`).
</single_sources_of_truth>
