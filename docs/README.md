# Citrine Documentation

Welcome to the Citrine documentation. This directory is organized by domain to help you navigate the system's architecture, conventions, and operational guidelines.

## Core System (`/core`)

The backbone of Citrine's intelligence, routing, and persistence.

- [Prompt Architecture](core/prompt_architecture.md)
  Our "Less is More" philosophy. Details how we enforce XML boundary constraints, affirmative redirection, and avoid overloading the LLM's attention budget.
- [ReAct Loop & Streaming](core/react_loop.md)
  The core execution engine. Covers how Citrine interleaves reasoning with tool dispatch, manages context dynamically, and recovers from stagnant AI loops.
- [Kernel & Telemetry](core/kernel.md)
  The transport layer. Explains how we use LiteLLM for routing, handle 5-tier XML parsing for broken reasoning models, and extract token telemetry.
- [Memory System](core/memory_system.md)
  Citrine's approach to knowledge storage. Details our lean 3-level architecture (System Prompt, Session Timeline SQLite database, and Instant Memory scratchpads).

## User Interface (`/ui`)

The frontend systems that bridge the terminal and the web.

- [UI Conventions](ui/ui_conventions.md)
  The definitive guide to Citrine's Textual TUI. Covers widget threading rules, our WCAG-compliant design system, streaming message components, and layout structures.
- [Web Architecture](ui/web_architecture.md)
  The browser-based interface. Details the FastAPI + React stack, WebSocket event bridging, and how we map the AgentUIBridge to a web client.

## Audio Subsystem (`/audio`)

Voice capabilities built for the terminal.

- [TTS Conventions](audio/tts_conventions.md)
  Text-to-speech implementation details. Explains our 19-stage text cleanup pipeline and how the Kokoro lazy-loading singleton prevents UI stutter.
- [STT Engine](audio/stt_engine.md)
  Speech-to-text implementation details. Covers our push-to-talk microphone flow and how we isolate Whisper inference in a background process using JSON IPC.

## Tooling & Operations (`/tools`, `/ops`)

Extending the agent's capabilities and monitoring the system.

- [Tool System](tools/tool_system.md)
  The execution pipeline for agent actions. Defines the `CitrineToolBox` registry, approval gating for risky commands, and how to write new `@toolbox.tool()` functions.
- [Config](ops/config.md)
  The configuration engine. Explains how runtime overrides, validation, and `.citrine/config.yaml` are loaded and applied across the system.
- [Performance Audit](ops/performance_audit.md)
  Benchmarking and profiling results. Contains historical performance analysis, optimization targets, and load testing data.
