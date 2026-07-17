# A Local-First, Terminal-Based Autonomous Agent Environment (v0.2.0 / Unit 668)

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

## What's with the name?

The name "Citrine" bridges geology, linguistics, and ancient mysticism, with meanings that map directly onto the framework's architecture:

- **The Linguistic Root:** Derived from the Latin *citrus* or French *citron* (lemon), the stone was originally just called "yellow quartz" before being officially named in 1556.
- **The Metaphysical Gemstone:** Ancient healers believed yellow quartz stimulated mental faculties and acted as an antidote to poison. This parallels the context hygiene pipeline (`history.py`, `session_log.py`), which aggressively sanitizes the context window to filter out stale tool outputs and bad tool loops—acting as a digital digestive system warding off poisoned context.
- **The Alchemical Stage (Citrinitas):** In classical alchemy, the creation of the Philosopher's Stone passes through *Nigredo* (blackness/chaos), *Albedo* (whiteness/purification), *Citrinitas* (yellowness/the dawning of solar light), and *Rubedo* (redness/ultimate wholeness). Citrine represents this dawning of clarity and structured architectural reasoning in chaotic development environments.
- **The Jungian Integration:** Psychologist Carl Jung mapped *Citrinitas* to the integration of purified insights into conscious life. This perfectly mirrors the system's asynchronous background daemon (`DreamLoop`), which takes raw, chaotic session logs (Nigredo), cleans them (Albedo), and synthesizes them into structured, permanent semantic memory (Citrinitas).

## Overview

Citrine is a highly unique, local-first prototype designed to act as a rigorous structural partner. To maximize the reasoning capabilities of smaller models, Citrine embraces a minimalist prompt philosophy. By offloading behavioral constraints to the system architecture rather than relying on complex role-playing instructions, the model is freed from the "Attention Tax" and can focus purely on task execution and file-system awareness.

Instead of relying on single-pass stochastic text generation, the agent relies on a robust **Model-Agnostic ReAct loop** for planning and structural validation. By leveraging LiteLLM's native function calling architecture alongside dedicated reasoning pipelines, the system structurally forces models like Gemma 4 and Qwen into a rigorous tool-aware reasoning process. The environment is completely stateless at runtime, using direct signal dispatch and asynchronous loops to persist and analyze context without freezing your UI.

## Key Features

### Core Capabilities

- ⚡ **Textual TUI**: A production-grade, asynchronous terminal user interface. Features a reactive component-driven architecture, a unified Tokyo Night semantic CSS and Python design system, and a robust zero-latency streaming pipeline that seamlessly parses thought processes.

![Citrine Terminal UI](docs/images/Citrine_ui_hero_page.png)

---

- 🗣️ **Seamless Zero-Latency TTS**: A fully localized, non-blocking audio engine powered by Kokoro. Enjoy real-time, gapless voice synthesis featuring smart markdown-stripping, background PyTorch throttling, and intelligent punctuation boundaries to deliver a perfectly natural voice.

---

- 🎙️ **Real-Time Voice Input (STT)**: Model-agnostic Speech-to-Text powered by Faster-Whisper. A dedicated background daemon streams mic input natively into the UI with sub-second latency, letting you talk naturally to Citrine.

---

- 🛡️ **Native Tooling Engine**: Utilizes LiteLLM's native JSON Schema validation and `role: tool` message structures. The `ToolExecutor` is scoped via `contextvars.ContextVar` for test isolation and safe concurrent use. Tool dispatch lifecycle events flow through a `ToolExecutionObserver` protocol, enabling headless runs via `NullToolObserver` without UI mocks.

---

- 🔘 **Interactive Next Steps**: Citrine can optionally generate context-aware, clickable buttons at the end of its responses. These UI-rendered "Next Steps" allow for fluid, zero-typing conversational continuity by automatically populating and submitting follow-up prompts on behalf of the user.
![Citrine Next Steps](docs/images/Citrine_ui_next_steps.png)

---

- 🚥 **Self-Correcting Execution**: An autonomous ReAct loop that inherently self-corrects on tool failures and manages stuck-state recovery gracefully without crashing the active UI turn.

---

### Memory Architecture

![Citrine Five Layer Memory Architecture](docs/images/Citrine_Five_Layer_Memory_Architecture.png)

- 💉 **Level 0 (System Prompt Injection)**: Dynamically constructs "working memory" every turn by injecting the semantic routing table, active scratchpad, and a background-generated **Workspace Wiki** that gives the agent instant architectural orientation without parsing ASTs on cold starts.
- 📜 **Level 1 (Session Timeline)**: Features continuous timeline logging (`MemoryScribe`) that writes raw turns to disk and indexes them in a SQLite FTS5 database for instantaneous cross-session keyword search.
- 🕰️ **Level 2 (Instant Memory)**: The model uses a robust `remember_fact` tool to instantly edit its permanent user profile (`USER.md`) with character budgets forcing manual curation. It also maintains a live `.citrine/sessions/[id]/scratchpad.md` as a dynamic mid-session to-do list.
- 🧠 **Level 3 (Semantic Auto-Injection)**: The system silently embeds your query and uses `sqlite-vec` to dynamically inject the top-K most relevant codebase and documentation chunks directly into the context window during the ReAct loop.
- 🗄️ **Level 4 (Dream Loop Consolidation)**: An asynchronous daemon acts as an automated "coffee break" janitor—synthesizing raw session logs into permanent, **Git-versioned** domain knowledge the moment you step away for 10 minutes, allowing you to track or revert her structural knowledge over time.

## Quickstart / Installation
>
> [!WARNING]  
> The system requires **Python 3.11+**.

1. Ensure Python 3.11+ is installed.
2. **Option A: Local (Ollama)** — Install [Ollama](https://ollama.ai) locally and ensure it's running. Pull the required embedding model:

   ```bash
   ollama pull nomic-embed-text:latest
   ```

   **Option B: Cloud (OpenRouter / Gemini)** — Create a `.env` file in the project root with your API key:

   ```env
   # OpenRouter (https://openrouter.ai/keys)
   OPENROUTER_API_KEY=sk-or-v1-your-key-here

   # Or Google Gemini
   # GOOGLE_API_KEY=your-key-here
   ```

   Then set the backend in `.citrine/config.yaml`:

   ```yaml
   kernel:
     backend: openrouter           # or: gemini, ollama (default), openai
     citrine_model: tencent/hy3:free   # any OpenRouter model slug
   ```

3. Install system dependencies for Audio (TTS & STT):

```bash
# Ubuntu/Debian — only needed if installing voice features (TTS/STT)
sudo apt-get install -y espeak-ng portaudio19-dev python3-pyaudio
```

1. Setup the environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Optional: TTS & STT (adds ~1.5GB for torch/kokoro/whisper)
pip install -r requirements-voice.txt
```

## Usage

To boot into the Citrine shell:

```bash
python main.py
```

Inside the unified cognitive shell, use standard natural language or try the slash commands:

- `/home` - Returns to the initial dashboard and generates a fresh session.
- `/clear` - Wipes the active timeline memory.
- `/exit` - Shuts down the agent and daemon.

### Execution Modes

Citrine supports three persistent execution modes, switched via slash command. The mode stays active until you change it or run `/clear`/`/home`.

| Command | Alias | Mode | Behavior |
| :--- | :--- | :--- | :--- |
| `/agent` | `/a` | **Agent** (default) | Full agentic execution. All tools available. AGENTS.md, FILE_TREE, and scratchpad are injected into the prompt. Skills are discovered on-demand via `list_skills` → `load_skill`. |
| `/plan` | `/p` | **Planning** | Full tool access, but the model is instructed to produce a structured plan as its response rather than immediately executing. |
| `/chat` | — | **Conversational** | Lightweight mode. Only `final_answer` and `research_op` are available. AGENTS.md, FILE_TREE, scratchpad, and failure conditions are stripped from the prompt to minimize token overhead. |

## Configuration

Customize Citrine's behavior by editing `.citrine/config.yaml`. See the [Configuration Reference](docs/CONFIG.md) for every tunable with defaults, consumers, and tuning guides for different model sizes.

### `kernel:` (LLM Backend & Generation)

Controls the LLM transport layer, model selection, and generation parameters.

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `backend` | `str` | `ollama` | LLM provider (`ollama`, `gemini`, `openai`, `openrouter`) |
| `base_url` | `str` | `http://127.0.0.1:11434` | Backend API URL |
| `citrine_model` | `str` | `qwen3.5_9b_citrine:latest` | Target model for main chat agent |
| `model_embedding` | `str` | `nomic-embed-text:latest` | Target model for semantic embeddings |
| `context_window` | `int` | `262144` | Default context window passed to model |
| `max_output_tokens` | `int` | `32768` | Reference output-token budget |
| `timeout_seconds` | `int` | `300` | Per-request network timeout in seconds |
| `chat_temperature` | `float` | `0.5` | Creativity limit for main chat agent |
| `dreamer_temperature` | `float` | `0.7` | Creativity limit for Dream Loop daemon |
| `enable_model_thinking` | `bool` | `true` | Passes 'think=True' for compatible models |
| `turn_tool_budget` | `int` | `15` | Maximum tool calls per conversational turn |
| `turn_max_iterations` | `int` | `20` | Maximum ReAct loop iterations per turn |

**`kernel.advanced_options:`**

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `num_keep` | `int` | `256` | Initial prompt tokens fixed in context cache |
| `keep_alive` | `int` | `-1` | Prevents unloading during polling wait |
| `seed` | `int` | `42` | Fixed random seed for reproducibility |

### `agent:` (ReAct Loop Internals)

Tuning knobs for the agent execution loop, streaming UI, and context management.

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `max_thinking_chars` | `int` | `8000` | Max chars of thinking blocks preserved |
| `final_answer_chunk_size` | `int` | `30` | Char chunk size for fake-streaming final_answer |
| `max_tool_result_chars` | `int` | `12000` | Hard cap on tool output chars before truncation |
| `semantic_auto_inject_top_k` | `int` | `3` | Number of semantic memory results auto-injected |
| `stream_flush_ms` | `int` | `150` | Min interval (ms) between UI flushes |
| `stream_telemetry_interval` | `int` | `10` | Frequency of tok/s recalculation during stream |
| `payload_token_threshold` | `int` | `2000` | Max tokens in user msg before Auto-Framing |
| `block_python_network` | `bool` | `true` | Blocks network access for run_python_snippet |

### `memory:` (Memory Pipeline)

Controls the DreamLoop, daemon, session management, and user profile.

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `git_versioning` | `bool` | `false` | Auto-commits to .citrine/memory/ |
| `dream_idle_timeout` | `int` | `600` | Seconds of silence before DreamLoop triggers |
| `promotion_threshold` | `int` | `100` | Line count for Librarian promotion |
| `wiki_enabled` | `bool` | `true` | Enable workspace wiki generation |
| `wiki_max_source_chars` | `int` | `15000` | Max chars of source fed to wiki generator |
| `staging_dirs` | `list` | `[tools, domain, workflows]` | Dirs scanned for promotion candidates |
| `repeat_intercept_threshold` | `int` | `2` | Identical tool-calls before loop detection |
| `daemon_check_interval` | `int` | `10` | Seconds between daemon checks |
| `stale_lock_timeout` | `int` | `3600` | Age before a dream lock file is cleared |
| `user_profile_max_chars` | `int` | `4096` | Hard cap on USER.md character count |
| `session_search_limit` | `int` | `5` | FTS results returned by session search |

**`memory.semantic:`**

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `max_indexed_files` | `int` | `500` | Cap on files indexed |
| `embedding_batch_size` | `int` | `50` | Batching for embedding API calls |
| `default_top_k` | `int` | `5` | Default number of semantic search results |
| `indexed_extensions` | `list` | `[.py, .md]` | File extensions indexed for semantic search |
| `result_display_max_chars` | `int` | `1500` | Max chars shown per search result |

### `murmurs:` (Ambient Idle Thoughts)

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `enabled` | `bool` | `true` | Agent occasionally prints idle thoughts |
| `tts` | `bool` | `false` | Agent speaks murmurs out loud |
| `check_interval` | `int` | `60` | Seconds between ambient murmur checks |
| `idle_threshold` | `int` | `180` | Seconds of UI inactivity before a murmur |

### `tts:` (Text-to-Speech)

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `enabled` | `bool` | `true` | Master switch for TTS output |
| `voice` | `str` | `af_heart` | Voice model selection |
| `speed` | `float` | `1.2` | Playback speed multiplier |
| `device` | `str` | `cpu` | Hardware device for TTS generation |
| `lang_code` | `str` | `a` | Language code (American English) |
| `torch_threads` | `int` | `4` | CPU threads for TTS generation |
| `samplerate` | `int` | `24000` | Audio playback sample rate |
| `split_pattern` | `str` | `\\n+` | Regex pattern for text chunking |

### Other Sections

| Category | Key | Type | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `workspace` | `ignore_dirs` | `list` | `[.git, node_modules]` | Dirs excluded from FILE_TREE.md |
| `ui` | `max_recent_tools` | `int` | `8` | Max tool calls shown in history |
| `(root)` | `verbose` | `bool` | `false` | Prints prompt and raw response to terminal |

## Folder Structure

```text
Citrine/
├── .citrine/                                      # Local configuration, memory databases, and logs (generated at runtime)
│   ├── prompts/                                   # Prompt policy files loaded by prompt_builder.py
│   │   ├── identity.md                            # Core agent identity and directives
│   │   ├── success_criteria.md                    # Agent mode success/failure criteria
│   │   ├── success_criteria_chat.md               # Chat mode success criteria (minimal)
│   │   ├── mode_chat.md                           # Conversational mode block
│   │   ├── mode_plan.md                           # Planning mode block
│   │   └── scratchpad_notice.md                   # Per-session scratchpad instruction
│   ├── skills.yaml                                # Workspace skill registry — controls which skills Citrine can discover and load
├── docs/                                          # Architectural documentation and research
│   ├── images/                                    # Diagrams and visual aids for docs
│   ├── research/                                  # Theoretical research and background material
│   ├── CONFIG.md                                  # Detailed reference for Citrine's configuration schema
│   ├── KERNEL.md                                  # Documentation for the LLM kernel adapter and generation pipeline
│   ├── MEMORY_SYSTEM.md                           # Explains the vector database, semantic memory loop, and background processes
│   ├── PROMPT_ARCHITECTURE.md                     # Guidelines on system prompt construction and constraints
│   ├── REACT_LOOP.md                              # Explains the core ReAct agent execution model
│   ├── STT_ENGINE.md                              # Whisper Speech-to-Text integration — real-time transcription, daemon process isolation
│   ├── TOOL_SYSTEM.md                             # Reference for Pydantic-based tool implementations
│   ├── TTS_CONVENTIONS.md                         # Text-to-speech routing and configuration
│   └── UI_CONVENTIONS.md                          # Guidelines for Textual-based UI development
├── evals/                                         # Evaluation frameworks and test scaffolding
│   ├── __init__.py
│   ├── check_prompt_consistency.py
│   ├── dataset.json
│   ├── judge.py
│   ├── run_ablations.py
│   └── run_evals.py                               # The main test harness for evaluating model performance
├── modelfiles/                                    # Modelfile templates for different backend setups
│   ├── Modelfile_gemma4_12b_citrine
│   ├── Modelfile_ornith_9b_citrine
│   └── Modelfile_qwen35_9b_citrine
├── scripts/                                       # Utility scripts
│   ├── count_doc_tokens.py
│   ├── run_tui_web.py
│   └── test_prompt_visibility.py
├── skills/                                        # Built-in skill playbooks and specialized instructions
│   ├── creative/
│   ├── research/
│   └── software-development/
├── src/                                           # Source code for Citrine
│   ├── daemon.py                                  # Idle daemon orchestrating background tasks
│   ├── agents/                                    # Core agent execution loops
│   │   ├── agent_loop.py                          # Bounded ReAct iteration loop — stream → parse → dispatch → persist
│   │   ├── background_agent.py                    # Abstract base class for background agents
│   │   ├── dream_loop.py                          # Background consolidation daemon for memory
│   │   ├── history.py                             # Context budget management (two-phase hollow + trim)
│   │   ├── interfaces.py                          # AgentUIBridge and ToolExecutionObserver protocols
│   │   ├── session_log.py                         # Typed session events and request projection pipeline
│   │   ├── session_summarizer.py                  # Exit-time LLM session summarization
│   │   ├── stagnation.py                          # Hash-based tool-call loop detection
│   │   ├── stream_filters.py                      # TTSContentFilter and ThinkTagAbsorber for streaming
│   │   ├── streaming.py                           # Panel lifecycle, chunk batching, and stream routing
│   │   ├── tool_observer.py                       # UIToolObserver and NullToolObserver implementations
│   │   ├── turn_bootstrap.py                      # Pre-loop turn setup (dir creation, unlock replay, prompt assembly)
│   │   └── wiki_loop.py                           # Background worker for summarizing workspace state
│   ├── audio/                                     # Speech synthesis and recognition
│   │   ├── stt_engine.py                          # Speech-to-text recognition system
│   │   ├── stt_server.py                          # RealtimeSTT daemon process for STT
│   │   ├── tts_engine.py                          # Text-to-speech synthesis
│   │   └── tts_parser.py                          # Chunks text intelligently for TTS streaming
│   ├── core/                                      # Foundation systems and bootstrapping
│   │   ├── boot.py                                # Application startup sequence
│   │   ├── commands.py                            # TUI command parsing (/exit, /clear, etc.)
│   │   ├── config.py                              # YAML configuration loader
│   │   ├── paths.py                               # Single INSTALL_DIR definition for the project root
│   │   ├── schemas.py                             # Pydantic schemas for data validation
│   │   ├── telemetry.py                           # Metrics and performance tracking
│   │   └── workspace.py                           # Handles reading .citrine/ and workspace boundary
│   ├── kernel/                                    # Abstracting the LLM Backend
│   │   ├── kernel_adapter.py                      # Normalizes requests to Ollama/OpenAI/Gemini/OpenRouter
│   │   ├── prompt_builder.py                      # Assembles system prompts from .citrine/prompts/ files
│   │   └── tool_parser.py                         # JSON argument sanitization and XML tool-call extraction
│   ├── memory/                                    # Persistent context management
│   │   ├── database.py                            # SQLite wrapper for persistent history
│   │   ├── memory_scribe.py                       # Session filesystem layout, turn writes, and tool result archival
│   │   └── semantic_search.py                     # Vector indexing and retrieval logic
│   ├── tools/                                     # Subsystem for executing discrete actions
│   │   ├── builtin/                               # Standard filesystem and reasoning tools
│   │   ├── code_intelligence.py                   # Code navigation and inspection tools
│   │   ├── subprocess_utils.py                    # Helpers for running bash commands
│   │   ├── tool_allowlist.py                      # Default unlocked tool set (includes list_skills and load_skill at startup)
│   │   └── tool_executor.py                       # ContextVar-scoped tool registry, workspace sandbox, and session binding
│   ├── ui/                                        # Textual UI components
│   │   ├── bridge.py                              # Thread-safe event bus between UI and Agent
│   │   ├── mixins/                                # UI component mixins (bridge, murmur, session, memory status)
│   │   │   └── memory_status_mixin.py             # Owns periodic memory-file polling (agent_panel is a pure renderer)
│   │   ├── theme.py                               # Color schemes and styling definition
│   │   └── widgets/                               # Individual TUI components (chat, sidebar, etc.)
│   │       └── agent_panel.py                     # Pure renderer — receives data via update_memory_status()
│   └── utils/                                     # Cross-cutting utilities
│       ├── file_utils.py                          # Filesystem helpers
│       └── llm_utils.py                           # Token estimation and encoding tools (single source of truth)
└── tests/                                         # Pytest suite mimicking src structure
    ├── agents/
    ├── audio/
    ├── core/
    ├── kernel/
    ├── memory/
    ├── tools/
    │   └── conftest.py                            # ContextVar-aware ToolExecutor test fixture
    ├── ui/
    └── utils/
```

## Architecture & Documentation

Each subsystem has its own deep-dive document in `docs/`:

| Document | Covers |
| --- | --- |
| [ReAct Loop](docs/REACT_LOOP.md) | The orchestration engine — turn lifecycle, tool dispatch, budget enforcement, stuck-agent recovery, streaming, context hygiene |
| [Tool System](docs/TOOL_SYSTEM.md) | Pydantic-based tool registry, built-in tool catalog, skill playbooks, security model, authoring guide |
| [Memory System](docs/MEMORY_SYSTEM.md) | Five-level memory architecture, semantic search, DreamLoop background task, Librarian promotion, and Workspace Wiki generation |
| [Kernel](docs/KERNEL.md) | LLM transport — request/response schemas, backend preparation, streaming, token telemetry, config system |
| [Prompt Architecture](docs/PROMPT_ARCHITECTURE.md) | Prompt philosophy — the Attention Tax, three prompt personas, runtime injection taxonomy, murmurs, XML conventions |
| [Configuration](docs/CONFIG.md) | Unified config reference — every key, type, default, consumer, tuning guides |
| [UI Conventions](docs/UI_CONVENTIONS.md) | Widget rules, key binding priorities, theme tokens |
| [TTS Conventions](docs/TTS_CONVENTIONS.md) | Kokoro TTS — three-thread architecture, 19-stage normalization pipeline, pronunciation overrides, streaming integration, interrupt mechanism |
| [STT Engine](docs/STT_ENGINE.md) | Whisper Speech-to-Text integration — real-time transcription, daemon process isolation |

---
*Citrine is an active prototype. Treat paths, commands, and requirements as rapidly evolving.*
