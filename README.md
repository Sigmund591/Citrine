# Citrine

A local-first, terminal-based autonomous agent environment engineered for local reasoning models.

```text  
   █████████   ███   █████               ███                     
  ███░░░░░███ ░░░   ░░███               ░░░                      
 ███     ░░░  ████  ███████   ████████  ████  ████████    ██████ 
░███         ░░███ ░░░███░   ░░███░░███░░███ ░░███░░███  ███░░███
░███          ░███   ░███     ░███ ░░░  ░███  ░███ ░███ ░███████ 
░░███     ███ ░███   ░███ ███ ░███      ░███  ░███ ░███ ░███░░░  
 ░░█████████  █████  ░░█████  █████     █████ ████ █████░░██████ 
  ░░░░░░░░░  ░░░░░    ░░░░░  ░░░░░     ░░░░░ ░░░░ ░░░░░  ░░░░░░  
```

![Citrine Petting a Peacock](docs/images/Citrine_hero.png)

Citrine gives local LLMs (Ollama, llama.cpp, vLLM) and hosted endpoints (OpenRouter, Gemini, OpenAI) a sandboxed workspace. It runs as an interactive Textual terminal UI or as a browser-based FastAPI + React 19 app.

Instead of stuffing long prompt guidelines into the context window, Citrine enforces security, tool sandboxing, turn budgets, and cache stability directly in Python code.

---

## Architecture & Project Structure

The project separates core runtime subsystems (`src/`), the terminal interface (`src/tui/`), the browser web interface (`src/web/`), and documentation (`docs/`).

### `src/` — Core System Architecture

```text
src/
├── agents/                      # ReAct execution loop and context management
│   ├── agent_loop.py            # Main ReAct loop runner and turn coordinator
│   ├── history.py               # Context budgeting, tool hollowing, and eviction
│   ├── hitl.py                  # Human-in-the-Loop gating and diff confirmation
│   ├── interfaces.py            # AgentUIBridge abstract interface
│   ├── llm_adapter.py           # LiteLLM transport bridge, backend provider mapping, and think control
│   ├── prompt_builder.py        # System prompt assembly with cache-friendly prefix layout
│   ├── response_parser.py       # Leaked XML/JSON parameter sanitizer and next steps parser
│   ├── session_log.py           # SSOT for conversation turns, events, and large tool archival
│   ├── stagnation.py            # Loop detection via digit-stripped hashing
│   ├── streaming.py             # Real-time token streaming and TTS chunk routing
│   ├── tool_dispatcher.py       # Tool batch execution, HITL gates, and wire sequence persistence
│   ├── tool_target.py           # Target resolution, skill detection, and tool unwrapping
│   ├── turn_bootstrap.py        # Turn directory setup, environment anchors, and prompt build
│   ├── turn_budget.py           # State machine for soft/hard tool limits and stranded detection
│   └── turn_recovery.py         # Stuck-agent recovery, thought truncation, and system notice nudges
├── audio/                       # Local voice subsystem
│   ├── __init__.py
│   ├── stt_engine.py            # LocalSTT IPC bridge communicating with Whisper daemon
│   ├── stt_server.py            # Standalone Whisper daemon process running on CPU
│   ├── tts_engine.py            # KokoroTTS singleton managing inference and audio player threads
│   ├── tts_filter.py            # Code-block filter preventing raw markdown from being spoken
│   └── tts_parser.py            # 19-stage deterministic text normalization pipeline
├── core/                        # System bootstrapping and shared configuration
│   ├── boot.py                  # Startup checks, environment probes, and highlighter prewarming
│   ├── checkpoint.py            # Git-backed workspace snapshotting and rollback
│   ├── commands.py              # Slash command registry and execution handlers
│   ├── config.py                # Dot-notation config loader, active model resolution, and backend deduction
│   ├── paths.py                 # Canonical paths (install, workspace, sessions) and directory protection sets
│   ├── probes.py                # Telemetry probes for hardware, memory metrics, and models
│   ├── schemas.py               # Core Pydantic contracts (LLMRequest, TurnEvent, metrics)
│   ├── telemetry.py             # Session performance metrics and latency tracking
│   ├── workspace.py             # Workspace root detection and FILE_TREE.md generator
│   └── workspace_manifest.py    # Workspace manifest loader, skill file resolution, and tool policy parser
├── memory/                      # Multi-tier memory, indexing, and persistence
│   ├── database.py              # SQLite FTS5 database for cross-session transcript indexing
│   ├── memory_scribe.py         # SSOT for .citrine/memory/ layout, MEMORY.md, and Git commits
│   ├── paths.py                 # Working memory artifact paths and session directory re-export shim
│   ├── rollback.py              # Canonical turn rollback and scratchpad scrubbing
│   └── session_store.py         # SSOT for session disk persistence, metadata queries, and title caching
├── intelligence/                # Structural AST analysis and multi-language syntax engine
│   ├── __init__.py
│   ├── ast_manager.py           # ASTManager for project symbol indexing and references
│   └── tree_sitter_parser.py    # Tree-sitter multi-language syntax support
├── tools/                       # Tool execution engine and built-in operations
│   ├── builtin/
│   │   ├── code_ops.py          # AST navigation, symbol lookup, and file type checking
│   │   ├── dispatch_ops.py      # call_tool meta-dispatcher preserving KV cache invariance
│   │   ├── file_ops.py          # Unified file reading, writing, surgical edits, diffs, and grep
│   │   ├── plan_ops.py          # Session-scoped plan.md
│   │   ├── scratchpad_ops.py    # Free-budget scratchpad notes for intra-turn hypotheses
│   │   ├── session_ops.py       # Past session queries (list, read, search)
│   │   ├── skill_ops.py         # list_skills and load_skill playbook activation
│   │   ├── sys_ops.py           # Sandboxed bash, isolated python snippets, and final_answer
│   │   ├── user_profile_ops.py  # USER.md fact mutations
│   │   └── web_ops.py           # SSRF-guarded web search and URL content fetching
│   ├── providers/
│   │   ├── __init__.py
│   │   └── mcp_provider.py      # Model Context Protocol (MCP) stdio client
│   ├── registry.py              # CitrineToolBox registry, schema minification, and dispatch
│   ├── subprocess_utils.py      # Async subprocess runner with timeout enforcement
│   ├── tool_allowlist.py        # SSOT for DEFAULT_UNLOCKED_TOOLS (10 baseline tools)
│   ├── tool_parser.py           # 5-tier fallback parser and SSOT argument deserializer
│   └── workspace_context.py     # Per-process workspace sandbox and path traversal blocker
└── utils/                       # Shared low-level utilities
    ├── __init__.py
    ├── file_utils.py            # Single-pass workspace file walker and Python AST tree iterator
    └── llm_utils.py             # C-level str.translate token estimation (SSOT)
```

### `src/tui/` — Terminal User Interface (Textual TUI)

```text
src/tui/
├── __init__.py                  # Package facade: TUI_DISABLED_NOTICE, lazy CitrineOS/run_tui exports
├── __main__.py                  # Dependency-gated entrypoint for `python -m src.tui`
├── app.py                       # CitrineOS app (extracted from main.py) and run_tui launcher
├── bridge.py                    # Textual TUI implementation of AgentUIBridge
├── command_provider.py          # Textual Command Palette integration (ctrl+p)
├── controllers/
│   ├── __init__.py
│   ├── bootstrap_controller.py  # Startup setup, scribe wiring, and highlighter prewarming
│   ├── command_controller.py    # Slash-command action dispatch via src.core.commands
│   ├── memory_status_controller.py # Real-time memory badge updates
│   ├── murmur_controller.py     # Idle timers and ambient background thoughts
│   ├── session_controller.py    # Session loading, creation, and timeline reconstruction
│   └── stt_controller.py        # SSOT for voice recording state and mic animations
├── messages.py                  # Internal Textual message definitions
├── mixins/
│   ├── __init__.py
│   └── message_handlers_mixin.py # Centralized TUI event handling logic
├── theme.py                     # WCAG AA compliant palette tokens across 11 themes
└── widgets/
    ├── agent_panel.py           # Right sidebar displaying tool budget and active memory
    ├── banner.py                # Welcome hero ASCII banner with dynamic width scaling
    ├── history_input.py         # Up/down arrow command history prompt input
    ├── messages.py              # UserMessage, AgentMessage, and ThinkingMessage widgets
    ├── session_panel.py         # Left sidebar listing past sessions
    ├── slash_hints.py           # Autocomplete popup for slash commands
    ├── status_bar.py            # Model indicator, spinner, context bar, and TPS telemetry
    └── work_group.py            # Collapsible container grouping turn reasoning and tool runs
```

### `src/web/` — Browser Interface (FastAPI + React 19)

```text
src/web/
├── __init__.py
├── __main__.py                  # CLI entrypoint for running the web server
├── api_router.py                # REST endpoints (sessions, models, telemetry, capabilities)
├── audio_service.py             # Server-side TTS endpoint and NDJSON streaming WAV adapter
├── bridge.py                    # WebUIBridge translating agent calls to async event queues
├── frontend/                    # React 19 + TypeScript + Tailwind SPA
│   ├── dist/                    # Production bundle served directly by FastAPI
│   ├── src/
│   │   ├── components/          # UI components (ChatTimeline, ThinkingBlock, ApprovalGate, etc.)
│   │   ├── hooks/               # useSocket (WebSocket protocol), chunkBatcher (per-frame chunk coalescing), and useAutoScroll
│   │   ├── utils/               # markdownSegmenter (incremental markdown) and widgetMatcher (visual widgets)
│   │   ├── App.tsx              # Root application layout and event routing
│   │   ├── index.css            # Base stylesheet and theme variable bindings
│   │   ├── main.tsx             # React entrypoint
│   │   ├── reducer.ts           # Pure state machine managing turns, tools, and rollback
│   │   ├── themes.ts            # Theme definitions matching TUI palette tokens
│   │   └── types.ts             # TypeScript interfaces for WebSocket messages and state
│   ├── index.html
│   ├── package.json
│   ├── tailwind.config.js
│   ├── tsconfig.json
│   └── vite.config.ts           # Dev server config with proxy to FastAPI backend
├── reconstruction.py            # Pure ViewModel projection from TurnEvents to nested frontend turns
├── security.py                  # Origin header validation and Sec-Fetch-Site CSRF defense
├── server.py                    # Lightweight FastAPI orchestrator mounting routes and static SPA
├── session.py                   # WebSession lifecycle owning agent, scribe, and executor instances
├── session_store.py             # Web session orchestrator merging memory state, turn history, and payloads
├── state.py                     # ACTIVE_SESSIONS registry (SSOT for live connections)
└── ws_handler.py                # WebSocket protocol handler, handshake, and async event drainer
```

---

## Documentation Index

Detailed architectural specs live under `docs/`:

### Core System (`docs/core/`)

- [Prompt Architecture](docs/core/prompt_architecture.md): Prefix cache stability, KV cache invariance via `call_tool`, XML boundary enforcement, and affirmative prompt framing.
- [ReAct Loop & Transport](docs/core/react_loop.md): Modular execution engine (`TurnBudget`, `ToolApprovalGate`, `LLMAdapter`), LiteLLM transport, backend provider normalization, context budgeting, and stuck-agent recovery.
- [Memory System](docs/core/memory_system.md): 3-tier architecture: Level 0 system prompt injection (`FILE_TREE.md`, `MEMORY.md`), Level 1 SQLite FTS5 session search, and Level 2 instant memory (`USER.md`, `plan.md`). Unified session disk persistence (`session_store.py`) and Git auto-indexing (`MemoryScribe`).

### User Interface (`docs/ui/`)

- [UI Conventions](docs/ui/ui_conventions.md): Textual TUI design system, widget threading rules, dedicated UI controllers (`BootstrapController`, `CommandController`, `STTController`), collapsible `WorkGroup`, and streaming text.
- [Web Architecture](docs/ui/web_architecture.md): FastAPI + React 19 browser interface, WebSocket event streaming, modular domain structure (`session_store`, `security`, `audio_service`), and unified turn rollback engine.

### Audio Subsystem (`docs/audio/`)

- [TTS Conventions](docs/audio/tts_conventions.md): 3-thread Kokoro TTS engine, 19-stage text normalization pipeline, markdown code-block filtering, and Web audio NDJSON streaming.
- [STT Engine](docs/audio/stt_engine.md): Push-to-talk speech transcription isolating Whisper in a child daemon via JSON IPC pipes, non-importing dependency detection, and UI controller state ownership.

### Tooling & Operations (`docs/tools/`, `docs/ops/`)

- [Tool System](docs/tools/tool_system.md): `CitrineToolBox` registry, 10 baseline unlocked tools, unified file editing (`write_file`), `call_tool` meta-dispatcher, 5-tier fallback XML parsing (`tool_parser.py`), skill playbook resolution, MCP stdio bridge, and path sandboxing. See also [Deferred Architecture](docs/tools/deferred_explorations.md) for alternatives evaluated during the tool unification ablation.
- [Configuration Reference](docs/ops/config.md): Complete guide to `.citrine/config.yaml`, dot-notation access, model and backend resolution, runtime logging separation, and model tuning recommendations.
- [Evaluation & Benchmarking](docs/ops/evals.md): Headless agent benchmark testbed, workspace seeding, trace scoring, tool ablations, and rubric evaluation.
- [Performance Audit](docs/ops/performance_audit.md): Import boundary verification, C-level string token estimation, O(1) eviction queues, memory leak guards, and flamegraph analysis.
- [Standalone Sub-Packages](docs/ops/standalone_subpackages.md): Embedding `src.core`, `src.intelligence`, `src.tools`, or `src.memory` as libraries in external applications without pulling UI or heavy wheels.

---

## Running Citrine

Install the capabilities you need; the core engine is 12 lightweight packages (~45MB) and each UI adds its own extra:

```bash
pip install -e .                # headless core (CLI router, agent loop, tools)
pip install -e ".[tui]"         # + Textual terminal UI
pip install -e ".[web]"         # + FastAPI/React browser interface
pip install -e ".[all]"         # everything, including intelligence and voice
```

`main.py` is a thin CLI router. It imports Textual, FastAPI, or tree-sitter only when the matching subcommand needs them, so headless installs never crash on missing UI wheels.

```bash
# Interactive TUI (default; requires citrine[tui])
citrine
citrine tui

# Web server, FastAPI + React SPA on http://127.0.0.1:8000 (requires citrine[web])
citrine web

# Frontend dev server with hot reload
cd src/web/frontend && npm run dev
```

Switch chat and plan modes with the `/chat` and `/plan` slash commands inside either UI. Run `citrine --help` for the full usage blurb. Missing extras print an install hint (e.g. `pip install "citrine[tui]"`) instead of a `ModuleNotFoundError` traceback.

---

## What's in the Name?

The name sits at the intersection of mineralogy, etymology, and classical alchemy:

- **Etymology:** Traced back to Latin *citrus* and French *citron* (lemon). For centuries the yellow quartz was known simply as quartz until officially named citrine in 1556.
- **Folklore:** Healers considered yellow quartz an antidote to venom and mental fog. That matches the goal of the context hygiene pipeline (`history.py`, `session_log.py`): scrubbing dirty tool residue and runaway loops before they poison the model's reasoning.
- **Alchemy:** Classical alchemy moves through four distinct stages: *Nigredo* (raw chaos), *Albedo* (washing and purification), *Citrinitas* (the first transmutation of light), and *Rubedo* (wholeness). Citrine represents that third transitional phase: structure crystallizing out of raw input.
- **Jungian Archetypes:** Carl Jung viewed *Citrinitas* as the dawn where fragmented thoughts consolidate into coherent self-awareness. Citrine's memory architecture follows the same trajectory: raw ephemeral turns (Nigredo) get indexed into searchable history (Albedo), then distilled into persistent user and domain knowledge (Citrinitas).
