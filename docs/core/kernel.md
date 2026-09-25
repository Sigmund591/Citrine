# The Kernel

How Citrine talks to language models.

Our core philosophy: **LiteLLM handles all network transport, Citrine handles all agent policy.**

The Kernel doesn't know *what* to say, and it doesn't decide *when* to use tools. It only knows how to:

1. Turn our internal `KernelRequest` into LiteLLM arguments.
2. Send the request to Ollama, OpenRouter, Gemini, etc.
3. Parse the streaming chunks into text, tools, and thinking.
4. Track tokens and latency.

## Architecture

```text
src/kernel/
├── kernel_adapter.py    ← Config loading, request prep, LiteLLM transport
├── prompt_builder.py    ← System prompt assembly
└── tool_parser.py       ← 5-tier XML tool extraction
```

## The Request/Response Contract

We use strict Pydantic models for the Kernel boundary so missing fields or bad types fail instantly, instead of crashing deep inside a LiteLLM network call.

- **`KernelRequest`:** Contains the messages, model name, temperature, budget limits, and available tools.
- **`KernelResponse`:** Contains the final text, extracted tool calls, and telemetry (tokens used, duration).
- **`TurnEvent`:** Every response or tool call is logged as a `TurnEvent` so we can perfectly reconstruct chat history across reloads.

## The Kernel Adapter (`kernel_adapter.py`)

When the Kernel boots, it reads `.citrine/config.yaml` to set up the active backend. We support live-swapping backends without restarting the app.

### Backend-Specific Quirks

LiteLLM handles most of the routing, but we have to babysit the arguments for different local servers:

- **Ollama:** We prefix models with `ollama_chat/` and strip `/v1` from the URL. We also merge custom `ollama_options` (like `num_keep`) directly into the payload. If Ollama emits multiple parallel tool calls with `index=0` (a known bug), we intercept and re-index them so they don't clobber each other.
- **Llama.cpp:** We prefix models with `openai/` to force LiteLLM's OpenAI router. We auto-correct the default port to `8080/v1` and pass samplers (`min_p`, `top_k`) via the `extra_body` field.
- **Gemini & OpenRouter:** We auto-prefix the model names, grab API keys from the environment, and let LiteLLM handle the endpoints.
- **OpenAI:** If you're running a local server that doesn't need auth (like vLLM), we inject a `"dummy"` API key so LiteLLM doesn't crash complaining about missing credentials.

### Thinking Tokens

We have a 3-state system for reasoning models (like DeepSeek R1 or QwQ):

- `True`: The user enabled thinking.
- `False`: The model *can* think, but we force it OFF. (We do this during crash recovery so the model can't bury its apology inside a thought block).
- `None`: The model doesn't support thinking.

## Tool Parsing (`tool_parser.py`)

Local reasoning models are notoriously bad at following strict JSON function-calling formats. They often wrap tools in XML or accidentally execute them inside their `<think>` blocks.

To fix this, we run all output through a 5-tier extraction system:

1. **Blockquote Shield:** We ignore tool calls wrapped in markdown quotes (`> ...`) so the model doesn't accidentally execute a tool it's just talking about.
2. **Code Block Shield:** We ignore tools inside fenced code blocks.
3. **Tier 1 (Wrapper JSON):** We look for `<tool_call>{"action": "..."}</tool_call>`.
4. **Tier 2 (Hermes XML):** We parse `<function=name><parameter=key>value</parameter></function>` blocks used by Hermes and Qwen.
5. **Tier 3 (Generic XML):** We parse nested parameter tags using standard element trees.

If the arguments are malformed JSON (like unescaped newlines), we replace them with `{}` and send an error back to the model so it can try again, rather than crashing the loop.

## Rate Limiting & Retries

If we hit a rate limit (HTTP 429) or a transient network timeout, the Kernel automatically backs off and retries:

1. It checks the `Retry-After` HTTP header.
2. If missing, it scans the raw error JSON payload for `retry_after`.
3. If still missing, it falls back to exponential backoff (capped at 30 seconds).

If a stream has already started yielding chunks and *then* the connection drops, we crash immediately. We don't retry mid-stream to avoid pasting fragmented garbage into the timeline.

## Streaming vs. Telemetry

The main loop calls `generate_stream()`, which yields three types of chunks:

- `("thinking", text)` for internal reasoning.
- `("agent", text)` for the final visible output.
- `{...}` (A dictionary) as the absolute final yield containing all token counts and durations. By yielding a dictionary last, the UI knows exactly when the stream is finished without needing a messy callback system.

*Note: All token estimation routes through `src.utils.llm_utils.estimate_tokens()`. We don't use LiteLLM's internal token counter because it often fails silently on local models.*
