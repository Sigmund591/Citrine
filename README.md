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

![Citrine Five Layer Memory Architecture](docs/images/Citrine_Five_Layer_Memory_Architecture.png)

Citrine is a highly unique, local-first prototype designed to act as a rigorous structural partner. To maximize the reasoning capabilities of smaller models, Citrine embraces a minimalist prompt philosophy. By offloading behavioral constraints to the system architecture rather than relying on complex role-playing instructions, the model is freed from the "Attention Tax" and can focus purely on task execution and file-system awareness.

Instead of relying on single-pass stochastic text generation, the agent relies on a robust **Model-Agnostic ReAct loop** for planning and structural validation. By leveraging LiteLLM's native function calling architecture alongside dedicated reasoning pipelines, the system structurally forces models like Gemma 4 and Qwen into a rigorous tool-aware reasoning process. The environment is completely stateless at runtime, using direct signal dispatch and asynchronous loops to persist and analyze context without freezing your UI.

## Key Features

- 🧠 **Local-First Inference**: Fully model-agnostic integration powered by Ollama and LiteLLM, optimized for highly capable native reasoners (e.g. `gemma4-citrine:latest` and `qwen3.5_9b_citrine`).
- ⚡ **Textual TUI**: A production-grade, asynchronous terminal user interface. Features a reactive component-driven architecture, a unified Tokyo Night semantic CSS and Python design system, and a robust zero-latency streaming pipeline that seamlessly parses thought processes.
- 🗣️ **Seamless Zero-Latency TTS**: A fully localized, non-blocking audio engine powered by Kokoro. Enjoy real-time, gapless voice synthesis featuring smart markdown-stripping, background PyTorch throttling, and intelligent punctuation boundaries to deliver a perfectly natural voice.
- 🎙️ **Real-Time Voice Input (STT)**: Model-agnostic Speech-to-Text powered by Faster-Whisper. A dedicated background daemon streams mic input natively into the UI with sub-second latency, letting you talk naturally to Citrine.
- 🛡️ **Native Tooling Engine**: Utilizes LiteLLM's native JSON Schema validation and `role: tool` message structures. The `ToolExecutor` calculates dynamic execution budgets and handles contextual truncation to protect against context window poisoning.
- 🗄️ **Asynchronous Loops & Micro-Dreams**: Features continuous timeline logging (`MemoryScribe`) and a background `DreamLoop` that acts as an automated "coffee break" janitor—consolidating your recent session into permanent memory the moment you step away for 10 minutes.
- 🧭 **Workspace Wiki**: A background daemon pass that crawls your codebase (`FILE_TREE.md`, recent git logs, key entry points) during idle time to automatically generate a `workspace_overview.md`. This gives the agent instant architectural orientation without needing to parse ASTs or read every file on cold starts.
- 🧬 **Git-Versioned Semantic Memory**: Citrine's cognitive growth is tracked in a fully decoupled, nested Git repository (`.citrine/memory`). Whenever the agent learns new domain knowledge or modifies tools, it automatically performs atomic local commits—allowing you to track or revert her structural knowledge over time.
- 🕰️ **Instant & Multi-Session Memory**: The model uses a robust, Hermes-style `remember_fact` tool to instantly edit its global or local directives (with character budgets forcing manual consolidation). It also maintains a live `.citrine/sessions/[id]/scratchpad.md` mid-session as a dynamic to-do list, and leverages `session_manager` to pull context across instantiations.
- 🔘 **Interactive Next Steps**: Citrine can optionally generate context-aware, clickable buttons at the end of its responses. These UI-rendered "Next Steps" allow for fluid, zero-typing conversational continuity by automatically populating and submitting follow-up prompts on behalf of the user.
- 🚥 **Self-Correcting Execution**: An autonomous ReAct loop that inherently self-corrects on tool failures and manages stuck-state recovery gracefully without crashing the active UI turn.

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

- `/clear` - Wipes the active timeline memory.
- `/exit` - Shuts down the agent and daemon.

## Configuration

Customize Citrine's behavior by editing `.citrine/config.yaml`. See the [Configuration Reference](docs/CONFIG.md) for every tunable with defaults, consumers, and tuning guides for different model sizes.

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
