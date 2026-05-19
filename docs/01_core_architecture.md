# Citrine: Core Architecture

Citrine is a lean, deterministic, local-first autonomous agent environment. Following a massive architectural distillation, the system eschews complex text-parsing hacks in favor of strict API-level structural routing.

## The ReAct Orchestration Layer

The agent operates on a continuous, bounded Think -> Act -> Observe loop (`agent_loop.py`):

1. **Think:** The model utilizes its native out-of-band reasoning capabilities (via LiteLLM).
2. **Act:** The model emits strict JSON tool calls.
3. **Observe:** The `ToolExecutor` runs the action and injects the result back into the context.

*Note: The loop is entirely deterministic. Extraneous background LLM calls (like automated post-mortems) have been removed to preserve compute and context purity.*

## Model-Agnostic Streaming

Citrine handles real-time terminal output and TTS via direct structural routing in `kernel_adapter.py`.

- When the API emits a reasoning chunk, the adapter yields a `("thinking", chunk)` tuple.
- When the API emits standard speech, it yields a `("agent", chunk)` tuple.
This eliminates the need for fragile regex parsing or artificial `<think>` tag injection, making the system natively compatible with Ollama, DeepSeek, Claude, and Gemini backends.

## Context Hygiene

To prevent context window exhaustion, the agent loop actively monitors token usage. If the token limit approaches, the outputs of the oldest tool calls are wiped from the active context, leaving only the tool invocation record.
