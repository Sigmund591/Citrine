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

*A Local-First, Terminal-Based Autonomous Agent Environment (v0.1.5 / Unit 668)*

![Citrine Petting a Peacock](docs/images/Citrine_hero.png)

## What's with the name?

The name "Citrine" bridges geology, linguistics, and ancient mysticism, with meanings that map directly onto the framework's architecture:

- **The Linguistic Root:** Derived from the Latin *citrus* or French *citron* (lemon), the stone was originally just called "yellow quartz" before being officially named in 1556.
- **The Metaphysical Gemstone:** Ancient healers believed yellow quartz stimulated mental faculties and acted as an antidote to poison. This parallels `agent_loop.py`, which aggressively sanitizes its context window to filter out bad tool loops—acting as a digital digestive system warding off poisoned context.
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

- 🛡️ **Native Tooling Engine**: Utilizes LiteLLM's native JSON Schema validation and `role: tool` message structures. The `ToolExecutor` calculates dynamic execution budgets and handles contextual truncation to protect against context window poisoning.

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
- 🧠 **Level 3 (Semantic Auto-Injection)**: Before the ReAct loop even begins, the system silently embeds your query and uses `sqlite-vec` to automatically inject the top-K most relevant codebase and documentation chunks directly into the prompt.
- 🗄️ **Level 4 (Dream Loop Consolidation)**: An asynchronous daemon acts as an automated "coffee break" janitor—synthesizing raw session logs into permanent, **Git-versioned** domain knowledge the moment you step away for 10 minutes, allowing you to track or revert her structural knowledge over time.

## Quickstart / Installation
>
> [!WARNING]  
> The system requires **Python 3.11+**.

1. Ensure Python 3.11+ is installed.
2. Install [Ollama](https://ollama.ai) locally and ensure it's running. You must pull the required embedding model:

   ```bash
   ollama pull nomic-embed-text:latest
   ```

3. Install system dependencies for Audio (TTS & STT):

```bash
# Ubuntu/Debian
sudo apt-get install -y espeak-ng portaudio19-dev python3-pyaudio
```

1. Setup the environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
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

## Configuration

Customize Citrine's behavior by editing `.citrine/config.yaml`. See the [Configuration Reference](docs/CONFIG.md) for every tunable with defaults, consumers, and tuning guides for different model sizes.

### Kernel Adapter settings: transport endpoint, model selection, reasoning mode, and backend generation knobs

```yaml
kernel:
  backend: ollama
  base_url: http://127.0.0.1:11434
  citrine_model: qwen3.5_9b_citrine:latest
  model_embedding: nomic-embed-text:latest
  context_window: 262144                    # Default context window passed to model requests as Ollama's num_ctx value.
  max_output_tokens: 32768                  # Reference output-token budget for model calls. The current runtime passes per-agent limits explicitly in orchestrator.py.
  timeout_seconds: 300                      # Per-request network timeout in seconds when calling the backend API.
  chat_temperature: 0.5                     # Creativity limit for the main chat agent's tool-loop and responses.
  dreamer_temperature: 0.7                  # Creativity limit for the background consolidation daemon (Dream Loop).
  enable_model_thinking: true               # Passes 'think=True' to the Ollama backend to enable reasoning/thinking tokens for compatible models.
  turn_tool_budget: 15                      # Maximum number of tool calls the agent can make per conversational turn.
  turn_max_iterations: 20                   # Maximum number of ReAct loop iterations (model round-trips) allowed per conversational turn.
  advanced_options:                         # Ollama specific options (hardware flags belong in the Modelfile to prevent VRAM thrashing).
    num_keep: 256                           # Keeps this many initial prompt tokens fixed in the context cache across generation. 
    keep_alive: -1                          # "-1" prevents Ollama from unloading during the polling wait between agents.
    seed: 42                                # Fixed random seed for more reproducible generations across runs.

# Terminal output. 
verbose: false                              # When true, prints each agent's prompt and raw response to the terminal. 

# Agent loop internals: tuning knobs for the ReAct loop, streaming, and context compression.
agent:
  max_thinking_chars: 8000                  # Max chars of thinking blocks preserved when the agent gets stuck. Larger models may benefit from more headroom.
  final_response_chunk_size: 30             # Char chunk size for fake-streaming final_response tool output. Affects perceived responsiveness.
  max_tool_result_chars: 12000              # Hard cap on tool output chars before truncation. Scales with context window dynamically.
  semantic_auto_inject_top_k: 3             # Number of semantic memory results auto-injected per turn.
  compression_threshold_pct: 0.5            # Context fullness % that triggers mid-session compression (0.0–1.0).
  compression_compress_pct: 0.7             # Fraction of oldest history to compress when triggered (0.0–1.0).
  stream_flush_ms: 150                      # Min interval (ms) between UI flushes during streaming. Lower = smoother but heavier.
  stream_telemetry_interval: 10             # How often (every Nth chunk) to recalculate tok/s during streaming.
  payload_token_threshold: 2000             # Max tokens in a user message before it gets Auto-Framed as a Document Payload.
  block_python_network: true                # When true, blocks network/internet access for the run_python_snippet tool.

# Citrine's murmurs: ambient idle thoughts.
murmurs:
  enabled: true                             # When true, the agent will occasionally print idle thoughts to the terminal when bored.
  tts: false                                # When true, the agent will speak its murmurs out loud using TTS.
  check_interval: 60                        # Seconds between ambient murmur timer checks.
  idle_threshold: 180                       # Seconds of UI inactivity before a murmur plays.

# Memory pipeline settings: DreamLoop staging, Librarian promotion, and semantic search.
memory:
  git_versioning: false                     # When true, auto-commits to .citrine/memory/ after file writes. Requires `git init` in that directory.
  dream_idle_timeout: 600                   # Seconds of absolute typing silence before the background DreamLoop triggers.
  promotion_threshold: 100                  # Line count at which a staging file (tools/ or domain/) is flagged for Librarian promotion.
  wiki_enabled: true                        # Enable workspace wiki generation during dream cycles.
  wiki_max_source_chars: 15000              # Max chars of source material fed to the wiki generator.
  staging_dirs:                             # Subdirectories under .citrine/memory/ scanned for promotion candidates. 
    - tools
    - domain
    - workflows
  repeat_intercept_threshold: 2             # Consecutive identical tool-call sequences before stagnant loop detection fires.
  daemon_check_interval: 10                 # Seconds between daemon checks for unconsolidated sessions.
  stale_lock_timeout: 3600                  # Age (seconds) at which a dream lock file is considered stale and auto-cleared.
  user_profile_max_chars: 4096              # Hard cap on USER.md character count. Power users may want more.
  session_search_limit: 5                   # Number of FTS results returned by session_manager search.
  exit_summary_max_chars: 60000             # Max chars of session history fed to the exit summarizer.
  semantic:                                 # Semantic search / indexing settings.
    max_indexed_files: 500                  # Cap on files indexed. Monorepos need higher, small projects need lower.
    embedding_batch_size: 50                # Batching for embedding API calls. Affects memory/speed tradeoff.
    default_top_k: 5                        # Default number of results returned from semantic search.
    indexed_extensions:                     # File extensions indexed for semantic search. Add ".js", ".ts", ".rs" etc. for non-Python projects.
      - ".py"
      - ".md"
    result_display_max_chars: 1500          # Max chars shown per search result.

# Text-to-Speech settings
tts:
  enabled: true                             # Master switch. Set to false to disable all TTS output.
  voice: "af_heart"                         # Options: "af_bella", "af_sarah", "af_heart", or blended: "af_heart(1)+af_nicole(5)"
  speed: 1.2
  device: "cpu"                             # Try "cuda" if you have a capable Nvidia GPU!
  lang_code: "a"                            # "a" for American English, "b" for British, "e" Spanish, "f" French, etc.
  torch_threads: 4                          # CPU threads for TTS generation. Too high starves the UI, too low stutters.
  samplerate: 24000                         # Audio playback sample rate. Should match model output (Kokoro outputs 24kHz).
  split_pattern: "\\n+"                     # Regex pattern for KPipeline text chunking. Splits long text into chunks for incremental synthesis.

# Workspace indexing settings.
workspace:
  ignore_dirs:                              # Directories excluded from FILE_TREE.md generation.
    - ".git"
    - "node_modules"
    - ".citrine"
    - "__pycache__"
    - "venv"
    - ".venv"

# MCP transport settings: controls the transport layer between the TUI and the tool server.
mcp:
  transport: "sse"                          # "stdio" (legacy subprocess pipes) or "sse" (HTTP/SSE over TCP).
  managed: true                             # If true, Citrine spawns the MCP server subprocess automatically.
  server_url: "http://127.0.0.1"            # Base URL for the SSE server (used when transport is "sse").
  port: 8000                                # TCP port for the SSE server.
  connect_timeout: 10                       # Seconds to wait for the SSE server to become available.
  max_retries: 5                            # Number of connection retry attempts with exponential backoff.

# UI behavior settings.
ui:
  max_recent_tools: 8                       # Max tool calls shown in the sidebar panel history.
```

## Architecture & Documentation

Each subsystem has its own deep-dive document in `docs/`:

| Document | Covers |
| --- | --- |
| [ReAct Loop](docs/REACT_LOOP.md) | The orchestration engine — turn lifecycle, tool dispatch, budget enforcement, stuck-agent recovery, streaming, context hygiene |
| [Tool System](docs/TOOL_SYSTEM.md) | FastMCP registry, MCP server/client, built-in tool catalog, skill playbooks, security model, authoring guide |
| [Memory System](docs/MEMORY_SYSTEM.md) | Five-level memory architecture — prompt injection, session timeline, instant memory, semantic search, DreamLoop consolidation |
| [Workspace Wiki](docs/WIKI_LOOP.md) | Background codebase scanning, file tree ingestion, automated architectural mapping |
| [Kernel](docs/KERNEL.md) | LLM transport — request/response schemas, backend preparation, streaming, token telemetry, config system |
| [Prompt Architecture](docs/PROMPT_ARCHITECTURE.md) | Prompt philosophy — the Attention Tax, three prompt personas, runtime injection taxonomy, murmurs, XML conventions |
| [Configuration](docs/CONFIG.md) | Unified config reference — every key, type, default, consumer, tuning guides |
| [UI Conventions](docs/UI_CONVENTIONS.md) | Widget rules, key binding priorities, theme tokens |
| [TTS Conventions](docs/TTS_CONVENTIONS.md) | Kokoro TTS — three-thread architecture, 19-stage normalization pipeline, pronunciation overrides, streaming integration, interrupt mechanism |

---
*Citrine is an active prototype. Treat paths, commands, and requirements as rapidly evolving.*
