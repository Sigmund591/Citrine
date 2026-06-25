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

# Citrine

*A Local-First, Terminal-Based Autonomous Agent Environment (v0.1.0)*

## What's with the name?

The name "Citrine" is inspired by **Citrinitas**, the classical alchemical stage representing the "dawning of solar light" and the awakening of profound consciousness. Rather than just acting as a passive operating system, Citrine provides an active, structured environment. It embodies this awakening by bringing clarity, rigorous architectural reasoning, and illuminating insights to chaotic development environments.

## Overview

Citrine is a highly unique, local-first prototype designed to act as a rigorous structural partner. To maximize the reasoning capabilities of smaller models, Citrine embraces a minimalist prompt philosophy. By offloading behavioral constraints to the system architecture rather than relying on complex role-playing instructions, the model is freed from the "Attention Tax" and can focus purely on task execution and file-system awareness.

Instead of relying on single-pass stochastic text generation, the agent relies on a robust **Model-Agnostic ReAct loop** for planning and structural validation. By leveraging LiteLLM's native function calling architecture alongside dedicated reasoning pipelines, the system structurally forces models like Gemma 4 and Qwen into a rigorous tool-aware reasoning process. The environment is completely stateless at runtime, using direct signal dispatch and asynchronous loops to persist and analyze context without freezing your UI.

## Key Features

- 🧠 **Local-First Inference**: Fully model-agnostic integration powered by Ollama and LiteLLM, optimized for highly capable native reasoners (e.g. `gemma4-citrine:latest` and `qwen3.5_9b_citrine`).
- ⚡ **Textual TUI**: A production-grade, asynchronous terminal user interface. Features a reactive component-driven architecture, a unified Tokyo Night semantic CSS and Python design system, and a robust zero-latency streaming pipeline that seamlessly parses thought processes.
- 🗣️ **Seamless Zero-Latency TTS**: A fully localized, non-blocking audio engine powered by Kokoro. Enjoy real-time, gapless voice synthesis featuring smart markdown-stripping, background PyTorch throttling, and intelligent punctuation boundaries to deliver a perfectly natural voice.
- 🎙️ **Real-Time Voice Input (STT)**: Model-agnostic Speech-to-Text powered by Faster-Whisper. A dedicated background daemon streams mic input natively into the UI with sub-second latency, letting you talk naturally to Citrine.
- 🛡️ **Native Tooling Engine**: Utilizes LiteLLM's native JSON Schema validation and `role: tool` message structures. The `ToolExecutor` calculates dynamic execution budgets and handles contextual truncation to protect against context window poisoning.
- 🗄️ **Asynchronous Loops & Micro-Dreams**: Features continuous timeline logging (`MemoryScribe`) and a background `DreamLoop` that acts as an automated "coffee break" janitor—consolidating your recent session into permanent memory the moment you step away for 10 minutes.
- 🧬 **Git-Versioned Semantic Memory**: Citrine's cognitive growth is tracked in a fully decoupled, nested Git repository (`.citrine/memory`). Whenever the agent learns new domain knowledge or modifies tools, it automatically performs atomic local commits—allowing you to track or revert her structural knowledge over time.
- 🕰️ **Instant & Multi-Session Memory**: The model uses a robust, Hermes-style `remember_fact` tool to instantly edit its global or local directives (with character budgets forcing manual consolidation). It also maintains a live `.citrine/sessions/[id]/scratchpad.md` mid-session as a dynamic to-do list, and leverages `recall_past_session` to pull context across instantiations.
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

You can customize Citrine's behavior (models, tool budgets, reasoning modes, TTS, and memory timeouts) by editing the `.citrine/config.yaml` file.

## Architecture & Documentation

Dive deep into the architecture of Citrine in the `docs/` folder:

- [Core Architecture & MCP Decoupling](docs/01_core_architecture.md)
- [Memory, Semantic Auto-Injection & Daemons](docs/02_memory_and_daemon.md)
- [Skills Architecture & Playbooks](docs/03_skills_and_playbooks.md)

---
*Citrine is an active prototype. Treat paths, commands, and requirements as rapidly evolving.*
