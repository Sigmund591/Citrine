# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What Citrine Is

A local-first, terminal-based autonomous agent environment (Python 3.11+). A Textual async TUI hosts a model-agnostic ReAct loop that drives local or cloud LLMs through LiteLLM, with a 3-level memory system, deterministic exit consolidation, and optional local voice (Kokoro TTS / Whisper STT).

**`AGENTS.md` is the authoritative agentic rulebook for this repo — read it before making changes.** It contains architectural guardrails (token estimation, context management, XML boundaries, module ownership table) that codify resolved anti-patterns. Deep-dive docs live in `docs/` (`core/react_loop.md`, `tools/tool_system.md`, `core/memory_system.md`, `core/prompt_architecture.md`, `ui/ui_conventions.md`, `ops/config.md`, `audio/tts_conventions.md`, `audio/stt_engine.md`) — consult the relevant one before touching a subsystem.

## Commands

```bash
# Setup
python -m venv .venv && source .venv/bin/activate
pip install -e ".[tui,dev]"              # core + TUI + pytest, ruff, textual-dev
pip install -e ".[all]"                  # adds web, intelligence, and voice extras
pip install -r requirements-voice.txt    # alternative: TTS/STT only (~1.5GB torch)

# Run the TUI (or: citrine / citrine web, via the console script)
python main.py

# Tests (pytest; tests/ mirrors src/ structure)
pytest tests/                            # full suite
pytest tests/agents/test_final_answer.py # single file
pytest tests/agents/test_final_answer.py -k test_name  # single test

# Lint
ruff check .

# Agent evaluations (LLM-as-a-Judge harness; requires a live model backend)
PYTHONPATH=. .venv/bin/python evals/run_evals.py <model_name>
```

Run `python main.py` after major refactors to verify the UI event loop isn't frozen or crashing on startup.

Testing conventions: mock all LLM network calls (`litellm.acompletion`) and filesystem writes in unit tests. The evals harness's `MockUI`/`MockScribe` stub methods must stay strictly synchronous — `agent_loop.py` calls them synchronously and async stubs silently swallow coroutines. `tests/tools/conftest.py` provides a `ToolExecutor` fixture that rebinds the module-level singleton to a temp workspace and restores it on teardown.

## Architecture

The system is three concentric layers. `main.py` is a ~70-line CLI router (`citrine`, `citrine tui`, `citrine web`) that imports no UI or server wheels eagerly; the Textual app itself lives in `src/tui/app.py` (`CitrineOS`), a deliberately thin composition root (~800 LOC cap; self-contained features get extracted into mixins under `src/tui/mixins/`). Optional subsystems (`src.tui`, `src.web`, `src.intelligence`, `src.audio`) gate on `src.core.probes` availability checks and degrade with install notices instead of `ModuleNotFoundError`.

**1. TUI layer (`src/tui/`):** Textual async TUI. The critical rule: never block the event loop. All UI updates from background threads route through `src/tui/bridge.py` via `post_message()`; heavy I/O goes through `asyncio.to_thread()` or `@work(thread=True)`. Widgets live in `src/tui/widgets/`; `agent_panel.py` is a pure renderer fed by `memory_status_mixin.py`.

**2. Agent layer (`src/agents/`)** — The ReAct loop (`agent_loop.py`) runs a bounded iteration cycle: stream → parse → dispatch tools → persist. It is decomposed into single-purpose modules: turn setup in `turn_bootstrap.py`, prompt compilation in `prompt_builder.py`, model transport and thinking control in `llm_adapter.py`, tool dispatch and wire sequencing in `tool_dispatcher.py`, stuck-agent recovery in `turn_recovery.py`, loop detection in `stagnation.py`, panel lifecycle in `streaming.py`, typed event storage in `session_log.py`. `chat_history` is the single source of truth; `request_messages` is rebuilt from it every iteration.

**Tools (`src/tools/`):** `src/tools/registry.py` holds the `CitrineToolBox` registry; `tool_parser.py` sanitizes JSON arguments and provides 5-tier fallback XML parsing; the `WorkspaceContext` (`src/tools/workspace_context.py`) is a module-level singleton (exactly one per process), so tools reach it via `get_executor()` from any thread. New tools use the `@toolbox.tool()` decorator with Pydantic-compatible annotations (`Annotated[str, Field(...)]`). Built-in tools live in `src/tools/builtin/`; the executor auto-handles path sanitization, so do not do it manually. `final_answer` is the mandatory terminal tool (a "format attractor" that pulls small reasoning models out of think channels).

**Memory (`src/memory/`):** Two layers: system-prompt injection of the MEMORY.md index and user profile (L0), and the session timeline via `memory_scribe.py` + SQLite FTS5 (L1), searchable through atomic session tools (`search_past_sessions`, `list_past_sessions`, `read_past_session` in `session_ops.py`) via the `session-recall` skill, delegating directly to `DatabaseManager` (`search_turns`) and `session_store` (`list_disk_sessions`, `load_persisted_session`). Consolidation is deterministic: `MemoryScribe.consolidate()` rebuilds the MEMORY.md index on app exit without background daemons or LLM calls.

**Module ownership** — Core modules across every layer (agents, memory, core, UI mixins and widgets) carry a header declaring `# Owns:` / `# Does NOT own:` boundaries; the full authoritative table is in AGENTS.md. Read the header before modifying a file, and put logic in the module that owns it — if a header says a module does NOT own something, find the module that does.

**Configuration** — Runtime config in `.citrine/config.yaml` (defaults in `.citrine/config.default.yaml`); workspace capabilities (skills, MCP servers, tool policies) in `.citrine/workspace.yaml`. Loaded by `src/core/config.py`. See `docs/ops/config.md` for every key.

## Critical Guardrails (from AGENTS.md — full detail there)

- **Token estimation:** all per-message estimation goes through `src/utils/llm_utils.estimate_tokens()` — never import `tiktoken` directly or inline heuristics (sole exception: `llm_adapter.py` full-payload telemetry).
- **Context budget:** all context-window management lives in `history.manage_context_budget()` (two phases: hollow old tool results, then drop oldest messages). Every assistant `tool_call` must keep its matching `tool` response — drop them together.
- **XML boundaries:** static tag names only (`<tool_result>`, `<system_notice>`).
- **Stuck-agent recovery:** the recovery turn must pass `think=False` to the model adapter to keep models from burying output in `<think>` blocks.
- **Prompt files:** when refactoring `.citrine/prompts/*.md`, isolate boundaries into `<success_criteria>` / `<failure_conditions>` tags.
- **API stability:** preserve external method signatures when refactoring `llm_adapter.py` / `agent_loop.py` unless explicitly asked.
- **Dead code:** delete it entirely — no commented-out blocks.

## Commit Messages

Conventional Commits (`feat(scope):`, `fix(scope):`, `refactor(scope):`, `docs(scope):`, `test(scope):`) with a bulleted body explaining *why* and the impact, not restating the diff.
