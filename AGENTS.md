---
---
<project_identity>

# Citrine: Agentic Rulebook

**Target:** AI Coding Agents modifying Citrine.
**Framework:** Textual (TUI), FastAPI + React (Web), LiteLLM.
</project_identity>

<workspace_skills>

## USEFUL SKILLS

Proactively leverage these skills (`load_skill <name>` or read `SKILL.md`):

- `code-intelligence`: Navigation, structural analysis, surgical edits.
- `version-control`: Git ops.
- `terminal-ops`: Bash ops.
- `humanizer`: **MANDATORY** for `/docs`. Enforces direct, punchy, senior-engineer tone. Strip AI-isms, academic fluff, and excessive passive voice.
</workspace_skills>

<documentation_pointers>

## ARCHITECTURE POINTERS

Read these before modifying subsystems:

- **Prompting:** `docs/core/prompt_architecture.md` (XML boundaries)
- **ReAct Loop:** `docs/core/react_loop.md`
- **UI:** `docs/ui/ui_conventions.md` & `docs/ui/web_architecture.md`
- **Memory:** `docs/core/memory_system.md`
- **Tools:** `docs/tools/tool_system.md`
- **Kernel/Config:** `docs/core/kernel.md` & `docs/ops/config.md`
- **Audio:** `docs/audio/tts_conventions.md` & `docs/audio/stt_engine.md`
</documentation_pointers>

<development_rules>

## CORE DEVELOPMENT & REFACTORING

1. **Tool Creation:** Use `@toolbox.tool()` from `src.tools.tool_executor` with Pydantic-compatible type annotations.
2. **API Stability:** Preserve external signatures in core modules (`kernel_adapter.py`, `agent_loop.py`).
3. **Prompts:** Isolate boundaries into `<success_criteria>` and `<failure_conditions>`.
4. **Testing:** `pytest` mirroring `src/`. Heavily mock LLM/Network/FS.
5. **Evals:** Test core loop changes via `evals/run_evals.py <model>`. Keep `MockUI`/`MockScribe` stubs strictly synchronous.
6. **Commits:** NEVER commit prematurely. Wait for user verification. Use Conventional Commits. Body must explain *why* and *impact*.
</development_rules>

<empirical_verification>

## EMPIRICAL VERIFICATION PROTOCOL

1. **Code > Comments:** Trust execution paths over docs.
2. **Before-and-After Proof:** Prove flaws exist with a trace/test before fixing. Execute exact same workload after fixing.
3. **Regression:** Run `pytest tests/` and `ruff check`. Attack edge cases and abort safety (`try/finally`).
</empirical_verification>

<architecture_guardrails>

## ARCHITECTURAL GUARDRAILS

- **Tokens:** Route per-message token estimation via `src/utils/llm_utils.estimate_tokens()` (except kernel telemetry).
- **Context:** Use `history.manage_context_budget()`. Evicting tool calls MUST atomically drop the assistant call and all sibling tool responses to prevent 400 Bad Request errors.
- **XML Boundaries:** Use strictly static tags (`<tool_result>`, `<system_notice>`, `<evicted_history>`, `<context_document>`).
- **Think Channel:** Use the `final_answer` tool for terminal responses. Recovery turns MUST pass `think=False` to the backend to lobotomy pure-thought loops.
- **Threading:** Agent loop runs in a worker thread. UI mutations MUST use `self.ui._invoke()`.
- **State:** `chat_history` is the single source of truth.
- **Module Boundaries:** One purpose per file. Don't inline cross-concern logic.
- **Dead Code:** Delete dead code entirely. No commented-out features.
- **Sandboxing:** `ToolExecutor` handles bash-escapes and workspace-relative paths. Network tools restrict loops/SSRF and validate redirects. Env vars strip secrets. `AGENTS.md` is strictly read-only.
- **Audio:** STT is isolated in a daemon (`stt_server.py`). TTS uses background threads.
- **Web UI:** Web integrates via `WebUIBridge`. Websocket `/ws` strictly validates `Origin`.
- **Gated Tools:** `_GATED_TOOLS` and `_FILE_EDIT_TOOLS` block execution via `wait_for_approval()`. Rejections return `[TOOL SKIPPED]`. Use `try/finally` to clean up dangling pending decisions.
</architecture_guardrails>

<single_sources_of_truth>

## SINGLE SOURCES OF TRUTH (SSOT)

- **Session State (`20668d2`, `c4b4a72`):** `SessionLog.chat_history` is the sole source of truth for turns and tool events. `request_messages` is always derived on demand.
- **Disk Persistence (`3d04416`, `a46439c`):** `src.memory.session_store` is the sole authority for session disk persistence, metadata queries (`list_disk_sessions`), title caching (`_SESSION_TITLE_CACHE`), relative time calculations, and presentation snapshot caching across TUI and Web.
- **Memory & Git Sync (`7aba8ea`):** `MemoryScribe.sync_memory_file()` is the sole authority for `.citrine/memory/` layout, `MEMORY.md` index generation, and Git auto-commits.
- **Turn Rollback & Scrubbing (`2073c31`):** `src.memory.rollback.rollback_turn_state()` is the sole engine for Git checkpoint restoration, turn pruning, and history reserialization; `MemoryScribe.clear_working_memory()` owns scratchpad scrubbing.
- **Tool Schemas & Dispatch (`5ce3d6b`):** `registry.get_litellm_tools()` emits only baseline tools + `call_tool`. Skill playbooks define schemas via markdown; dynamic tools execute strictly via `call_tool`.
- **Argument Deserialization (`50007df`):** `tool_parser.sanitize_json_arguments()` is the sole deserializer for tool calls.
- **Skill Manifest & Resolution (`daac088`):** `src.core.workspace_manifest` is the sole resolver for skill file paths (`resolve_skill_file()`) and `SKILL.md` frontmatter tool policy parsing (`parse_skill_allowed_tools()`) across TUI, CLI, and Web.
- **Diffs & File Edits (`7aba8ea`):** `file_ops` (`apply_edits_to_content()`, `generate_unified_diff()`) unifies simulation across HITL previews and disk writes.
- **Path Resolution (`3e43d66`):** Canonical workspace paths, subdirectories (`.citrine/`, `sessions/`, `logs/`, `memory/`, `turns/`, `citrine.db`), and directory ignore/protection sets (`IGNORED_PARTS`, `PROTECTED_READ_ONLY_DIRS`) route strictly through `src.core.paths` (`INSTALL_DIR`, `WORKSPACE_ROOT`, `get_citrine_dir()`, `get_sessions_dir()`, `get_session_dir()`, `get_logs_dir()`, `get_memory_dir()`, `get_db_path()`, `get_turns_dir()`).
- **Model & Backend Resolution:** `src.core.config` (`get_active_model()`, `resolve_backend_for_model()`) is the sole resolver for active model selection and backend deduction across TUI widgets, Web sessions, probes, and turn bootstrap.
- **Command Dispatch (`2a8d7f8`):** `src.core.commands.COMMAND_REGISTRY` and `resolve_command()` define canonical slash commands, aliases, scoping (`CommandScope`), and action dispatch across TUI and Web.
- **Telemetry Probes (`440d010`):** `src.core.probes` is the sole provider of hardware, memory, murmur, and model telemetry across TUI controllers and Web endpoints.
- **Audio Cache & Prewarm (`440d010`):** `src.audio.tts_engine` (`_TTS_CACHE`, `_tts_cache_key`, `prewarm_tts()`) owns synthesis caching and pipeline prewarming across runtimes.
- **Audio State (`d0962ce`):** `STTController.is_recording` owns voice recording state; `boot.is_stt_available()` owns dependency detection; `stt_engine.py` is purely an IPC pipe bridge.
- **Turn Quotas (`4072d96`):** `src/agents/turn_budget.TurnBudget` is the sole state machine for tool limits, iteration ceilings, and stuck detection.
- **Approval Gating (`4072d96`):** `src.agents.hitl.ToolApprovalGate` and `is_gated_tool()` govern HITL gating.
- **Active Web Sessions (`6b72290`, `src/web/state.py`):** `src.web.state.ACTIVE_SESSIONS` owns live web connections; `src.web.security` owns origin validation and CSRF defenses.
- **Lifespan Scoping & Capability Fanout (`b94460f`):** `src.web.server.lifespan` owns one-time workspace indexing (`state.WORKSPACE_INDEXED`); `src.web.api_router` fans out capability toggles across `ACTIVE_SESSIONS.values()`.
</single_sources_of_truth>
