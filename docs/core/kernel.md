# The Kernel

How Citrine communicates with local inference engines and hosted LLM providers.

## Core Principle

**LiteLLM handles network transport; Citrine handles agent policy.**

The Kernel layer does not decide when to call tools or how to format user instructions. Its job is strictly defined:

1. Transform internal `KernelRequest` objects into provider-specific parameters.
2. Dispatch calls to Ollama, llama.cpp, OpenRouter, Gemini, or custom OpenAI endpoints.
3. Stream tokens, thinking traces, and tool calls back to the agent loop.
4. Deserializes tool arguments and tracks token telemetry.

---

## Module Layout

```text
src/kernel/
├── kernel_adapter.py    ← Configuration loading, payload mapping, LiteLLM transport
├── prompt_builder.py    ← System prompt assembly with cache-friendly prefix ordering
└── tool_parser.py       ← 5-tier fallback XML tool parser and argument deserializer
```

---

## Contracts & Data Flow

We enforce strict Pydantic schemas at the transport boundary to catch malformed fields before payloads hit network sockets:

- **`KernelRequest`:** Enforces model name, message list, temperature, active tool schemas, thinking token flags, and max output tokens.
- **`KernelResponse`:** Standardizes model output, extracted tool calls, finish reasons, and raw duration metrics.
- **`TurnEvent`:** Structured event records logged to `SessionLog` for exact timeline re-hydration.

---

## The Kernel Adapter (`kernel_adapter.py`)

The adapter normalizes provider quirks across local and hosted backends, loading settings dynamically from `.citrine/config.yaml`:

### Provider Normalization

- **Ollama:** Models are prefixed with `ollama_chat/` and base URLs have `/v1` stripped. Merges `num_keep`, `keep_alive`, and custom seed options into request parameters. Ollama has a known bug where parallel tool calls emit duplicate `index=0`; the adapter re-indexes these dynamically to prevent tool collisions.
- **Llama.cpp (llama-server):** Prefixed with `openai/` to force LiteLLM's standard router. Auto-points to port `8080/v1` and passes samplers (`min_p`, `top_k`) through LiteLLM's `extra_body`.
- **OpenAI & vLLM:** Local self-hosted servers running without authentication receive a dummy API key (`"dummy"`) so LiteLLM doesn't abort on missing credentials.
- **Gemini & OpenRouter:** Automatically prepends provider prefixes, reads API keys from environment variables or `config.yaml`, and routes to respective upstream endpoints.

### Reasoning Models & Think Channels

The adapter supports a tri-state control for test-time reasoning tokens:

- `True`: Thinking enabled (default for models like DeepSeek-R1, QwQ).
- `False`: Explicitly disabled. Used during loop recovery turns ("Think Lobotomy") to prevent models from hiding apologies inside thought blocks.
- `None`: Thinking unsupported by the model architecture.

### Streaming Lifecycle

`generate_stream()` yields typed chunks directly to `StreamHandler`:

1. `("thinking", text)`: Raw internal reasoning tokens from `<think>` blocks.
2. `("agent", text)`: Visible assistant prose.
3. `dict`: A terminal telemetry dictionary containing `finish_reason`, input tokens, output tokens, and elapsed seconds. Yielding a dictionary as the terminal chunk signals the end of the stream without requiring external callbacks.

---

## Tool Deserialization & Parsing (`tool_parser.py`)

Small or quantised local models frequently fail to output clean JSON tool calls, wrapping them in XML tags or embedding them inside markdown.

### Single Source of Truth for Deserialization

`tool_parser.sanitize_json_arguments()` is the sole deserializer for tool calls across Citrine. It sanitizes unescaped newlines, trailing commas, single-quoted JSON strings, and malformed arrays before dispatching to Python functions.

### 5-Tier Fallback Parsing

When native JSON function calling fails, output is scanned through a 5-tier fallback parser:

1. **Blockquote Guard:** Ignores tool calls inside markdown quotes (`> ...`) to prevent executing quoted conversation examples.
2. **Fenced Code Guard:** Ignores tools inside code blocks (` ``` ... ``` `).
3. **Tier 1 (Wrapper JSON):** Parses `<tool_call>{"action": "..."}</tool_call>` patterns.
4. **Tier 2 (Hermes XML):** Parses `<function=name><parameter=key>value</parameter></function>` formats.
5. **Tier 3 (Generic XML):** Parses arbitrary nested XML parameter tags.

If argument deserialization fails after all parsing passes, the adapter injects a structured error notice back into the context window, giving the model an immediate opportunity to self-correct.

---

## Retries & Network Resilience

- **Transient Errors:** Backs off on HTTP 429 and network timeouts using `Retry-After` headers, falling back to exponential backoff capped at 30 seconds.
- **Mid-Stream Drops:** If a connection fails after token generation has begun, the adapter aborts immediately. It never retries mid-stream to avoid injecting fragmented text into the timeline.
