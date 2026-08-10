# The Kernel

> Citrine's LLM transport layer — how requests are built, routed, streamed, and instrumented.

## Overview

The Kernel is the thin, opinionated adapter between Citrine's agent logic and the actual LLM backend. It makes one architectural bet: **LiteLLM handles all transport, Citrine handles all policy.**

The kernel never decides *what* to say or *when* to call tools. It only knows how to:

1. Transform a `KernelRequest` into LiteLLM kwargs.
2. Send the request (streaming or non-streaming).
3. Normalize the response into a `KernelResponse`.
4. Yield telemetry (token counts, duration, context utilization).

Everything else — prompt assembly, tool dispatch, budget enforcement, loop control — lives outside the kernel.

---

## Architecture

```text
src/kernel/
├── kernel_adapter.py    ← KernelAdapter: config loading, request preparation, LiteLLM transport
├── prompt_builder.py    ← PromptBuilder: system prompt assembly (documented in MEMORY_SYSTEM.md)
└── tool_parser.py       ← XML tool extraction from raw LLM strings

src/core/
├── boot.py              ← Environment bootstrapping, logger sanitization, ALSA muting
├── schemas.py           ← KernelRequest / KernelResponse Pydantic models
└── config.py            ← Singleton config loader (dot-path access to config.yaml)
```

### Data Flow

```text
ReActAgent (agent_loop.py)
    │
    ├──► Builds request_kwargs (messages, model, temperature, tools, etc.)
    │
    ├──► KernelRequest(**request_kwargs)         ← Pydantic validation
    │
    ├──► StreamHandler.stream_response(request)
    │         │
    │         └──► KernelAdapter.generate_stream(request)
    │                   │
    │                   ├──► _prepare_litellm_kwargs()  ← Backend-specific transforms
    │                   ├──► litellm.acompletion(**kwargs, stream=True)
    │                   │
    │                   ├──► Yields ("thinking", chunk) tuples
    │                   ├──► Yields ("agent", chunk) tuples
    │                   ├──► Accumulates tool_calls_buffer from deltas
    │                   │
    │                   └──► Yields final telemetry dict
    │
    └──► KernelResponse (non-streaming path used by background agents)
              │
              └──► KernelAdapter.generate(request)
                        │
                        └──► litellm.acompletion(**kwargs)  ← Awaited, not streamed
```

---

## The Request/Response Contract

### `KernelRequest` ([schemas.py](src/core/schemas.py))

```python
class KernelRequest(BaseModel):
    messages: List[Dict[str, Any]]
    model: str
    max_output_tokens: int
    temperature: float = 0.2
    context_window: int
    enable_thinking: bool = False
    tools: Optional[List[Dict[str, Any]]] = None
```

| Field | Purpose |
| --- | --- |
| `messages` | The full message list (system + history + tool results). Already trimmed by `history.py`. |
| `model` | Raw model name from config (e.g., `ornith_9b_citrine:latest`). The kernel adds the backend prefix. |
| `max_output_tokens` | Hard cap on generation length. Passed as both `max_tokens` and `num_predict` (Ollama). |
| `temperature` | Per-request temperature. The ReAct loop uses `chat_temperature`; background agents may use their own configured values. |
| `context_window` | The total context budget. Used for telemetry calculations, not directly passed to the model (Ollama gets it via `advanced_options`). |
| `enable_thinking` | When true, passes `think=True` to Ollama for out-of-band reasoning tokens. Only supported by compatible models. |
| `tools` | LiteLLM-format tool schemas (`{"type": "function", "function": {...}}`). `None` when budget is exhausted. |

> [!NOTE]
> `model` in the request is the *raw* name from config. The kernel's `_prepare_litellm_kwargs()` transforms it into the backend-specific format (e.g., `ornith_9b_citrine:latest` → `ollama_chat/ornith_9b_citrine:latest`). Callers never need to know the backend.

### `KernelResponse` ([schemas.py](src/core/schemas.py))

```python
class KernelResponse(BaseModel):
    text: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    backend: Literal["litellm"]
    tool_calls: Optional[List[Dict[str, Any]]] = None
    context_limit: int = Field(default=0)
    duration: float = Field(default=0.0)
```

| Field | Purpose |
| --- | --- |
| `text` | The model's raw text output (may be empty if the model only produced tool calls). |
| `prompt_tokens` | Input token count. From LiteLLM `usage` if available, else estimated as `len(str(messages)) / 4`. |
| `completion_tokens` | Output token count. From LiteLLM `usage` if available, else `0`. |
| `backend` | Always `"litellm"`. Exists for future multi-backend support. |
| `tool_calls` | Normalized tool call list: `[{"id": "...", "type": "function", "function": {"name": "...", "arguments": "..."}}]`. |
| `context_limit` | The context window size used for this request. For UI display and telemetry. |
| `duration` | Wall-clock seconds for the LLM call. Measured with `time.perf_counter()`. |

---

## The Kernel Adapter ([kernel_adapter.py](src/kernel/kernel_adapter.py))

### Initialization

```python
class KernelAdapter:
    def __init__(self):
```

On init, the adapter:

1. Reads the shared configuration singleton and extracts the `kernel:` section.
2. Sets `litellm.suppress_debug_info` / `set_verbose` based on the global `verbose` flag.
3. Reads `backend`, `base_url`, and `timeout_seconds`.

The `full_config` (entire YAML) is stored alongside `config` (just the `kernel:` section). The ReAct agent reads from `self.kernel.config` to get model names, temperatures, budgets, etc.

### Backend-Specific Preparation (`_prepare_litellm_kwargs`)

This method transforms a `KernelRequest` into the dict that gets splatted into `litellm.acompletion()`. The transforms are backend-specific:

#### Ollama Backend

```python
if self.backend == "ollama":
    # 1. Prefix the model name
    kwargs["model"] = f"ollama_chat/{model_name}"
    
    # 2. Strip /v1 from base URL (Ollama uses its own API format)
    kwargs["api_base"] = api_base  # after stripping /v1
    
    # 3. Merge advanced_options directly into kwargs
    for k, v in advanced.items():
        kwargs[k] = v
    
    # 4. Set num_predict (Ollama's max_tokens equivalent)
    kwargs["num_predict"] = request.max_output_tokens
    
    # 5. Enable thinking if requested
    if request.enable_thinking:
        kwargs["think"] = True
```

**Key decisions:**

- **`ollama_chat/` prefix**: LiteLLM uses this prefix to route to the Ollama chat completion endpoint (vs. the raw generate endpoint). The adapter strips any existing `ollama/` or `ollama_chat/` prefix before re-adding to prevent double-prefixing.

- **`/v1` stripping**: If the user configured `base_url: http://localhost:11434/v1` (OpenAI-compatible), the adapter strips it because Ollama's native API doesn't use `/v1`.

- **`ollama_options` passthrough**: Ollama-specific kwargs from `kernel.ollama_options` (e.g. `num_keep`, `keep_alive`, `seed`) are merged directly into the LiteLLM kwargs dict. This is a flat merge — the key names must be valid LiteLLM/Ollama parameters. Falls back to deprecated `kernel.advanced_options` with a logged warning.

#### Gemini Backend

```python
elif self.backend == "gemini":
    if "api_base" in kwargs:
        del kwargs["api_base"]
```

Gemini uses LiteLLM's built-in routing (API key from environment). The adapter only strips `api_base` since Gemini doesn't use custom base URLs.

#### OpenRouter Backend

```python
elif self.backend == "openrouter":
    model_name = request.model
    if not model_name.startswith("openrouter/"):
        kwargs["model"] = f"openrouter/{model_name}"
    if "api_base" in kwargs:
        del kwargs["api_base"]

    # Reasoning tokens — only when the model is thinking-capable
    # AND the request hasn't forced thinking off (stranded recovery).
    if self.config.get("enable_model_thinking", False) and request.enable_thinking:
        kwargs["include_reasoning"] = True
```

LiteLLM natively routes `openrouter/*` models using `OPENROUTER_API_KEY` from the environment. The adapter auto-prefixes the model name with `openrouter/` if the user didn't include it, so `citrine_model: tencent/hy3:free` in config becomes `openrouter/tencent/hy3:free` at request time. Like Gemini, `api_base` is stripped since LiteLLM handles endpoint routing internally.

**Reasoning tokens:** When `enable_model_thinking` is `true` in config and the request hasn't explicitly disabled thinking (e.g., stranded-agent recovery), the adapter passes `include_reasoning=True` as a top-level LiteLLM kwarg. LiteLLM handles the provider-specific body injection internally and normalizes the response into `reasoning_content` on deltas.

**Environment setup:** Set `OPENROUTER_API_KEY` in `.env` — the key is loaded at boot via `python-dotenv`.

**Model slugs:** Use the short OpenRouter slug directly (e.g., `deepseek/deepseek-v4-flash`, `tencent/hy3:free`). The `:free` and `:floor` suffixes pass through to OpenRouter's API.

#### Llama.cpp Backend

```python
elif self.backend == "llamacpp":
    model_name = request.model
    if not model_name.startswith("openai/"):
        kwargs["model"] = f"openai/{model_name}"

    api_base = self.base_url
    if api_base == "http://127.0.0.1:11434":
        api_base = "http://127.0.0.1:8080/v1"
    elif not (api_base.endswith("/v1") or api_base.endswith("/v1/")):
        api_base = api_base.rstrip("/") + "/v1"

    kwargs["api_base"] = api_base
    kwargs["api_key"] = os.environ.get("OPENAI_API_KEY", "dummy")

    llama_opts = self.config.get("llamacpp_options", {})
    extra = llama_opts.copy() if llama_opts else {}

    if request.enable_thinking:
        extra["think"] = True
    elif self.config.get("enable_model_thinking", False):
        extra["think"] = False

    if extra:
        kwargs["extra_body"] = extra
```

The `llamacpp` backend is explicitly designed to interface with `llama-server`. It forces LiteLLM to use its OpenAI-compatible router by prefixing the model with `openai/`. 

**Key behaviors:**
- **Auto-Correction**: If the user leaves the default Ollama port (`11434`) in their config, the kernel automatically corrects it to the standard `llama-server` port (`8080/v1`). It also ensures the `/v1` suffix is appended.
- **Backend-Specific Options (`llamacpp_options`)**: Read from `kernel.llamacpp_options` in config (falls back to deprecated `advanced_options` with a warning). Unlike the Ollama backend which splats options into top-level kwargs, the `llamacpp` backend passes them into `extra_body`. LiteLLM injects `extra_body` directly into the JSON payload sent to the server, allowing power users to pass `llama-server` specific samplers (like `tfs_z`, `typical_p`, `min_p`, `mirostat`, or `cache_prompt`).
- **Thinking/Reasoning**: When `enable_model_thinking` is `true` and the request has thinking enabled, the adapter injects `"think": true` into `extra_body`. For `llama-server` started with `--jinja`, this activates the `<think>` tag for compatible models. During stranded-agent recovery, `"think": false` is injected to force the model out of the think channel.

#### OpenAI Backend

```python
elif self.backend == "openai":
    kwargs["api_base"] = self.base_url
    kwargs["api_key"] = os.environ.get("OPENAI_API_KEY", "dummy")
```

For OpenAI-compatible endpoints (vLLM, LocalAI, etc.). The adapter reads `OPENAI_API_KEY` from the environment when available (e.g., for the real OpenAI API), falling back to `"dummy"` for local servers that don't require authentication.

### Common kwargs (All Backends)

Every request gets:

```python
kwargs = {
    "model": request.model,
    "messages": request.messages,
    "temperature": request.temperature,
    "max_tokens": request.max_output_tokens,
    "timeout": self.timeout,
}
```

Plus `stream=True` and `stream_options={"include_usage": True}` for streaming requests, and `tools=request.tools` if tools are present.

---

## Token Counting & Telemetry

### `_calculate_telemetry_metrics()`

Called before every generate/generate_stream to compute:

1. **`limit`** (context window): Tries `request.context_window` first, then `litellm.get_max_tokens(model)`, then hardcoded fallbacks (8192 for Qwen models, 4096 otherwise).

2. **`current_tokens`** (input token count): Delegates exclusively to `estimate_tokens(str(messages))` from `src.utils.llm_utils`.

> [!IMPORTANT]
> All token estimation routing must go through `llm_utils.estimate_tokens()` as the single source of truth. The kernel no longer attempts to use `litellm.token_counter()` for per-message estimates, as it often fails silently for local models and caused discrepancies between budget projection and telemetry.

### Where Telemetry Goes

Token counts and timing flow through to:

- **`KernelResponse`** fields: `prompt_tokens`, `completion_tokens`, `context_limit`, `duration`.
- **Streaming telemetry dict**: The final yield from `generate_stream()` contains the same fields.
- **`TelemetryEmitter`** in the ReAct loop: Records per-iteration metrics to `{turn_dir}/{turn_id}_telemetry.jsonl`.
- **UI status bar**: Shows tokens/second during streaming, context utilization after each iteration.

---

## The Two Generation Paths

### Non-Streaming: `generate()`

Used by the background agents for one-shot consolidation and workspace-wiki generation. The foreground ReAct loop uses `generate_stream()`.

```python
async def generate(self, request: KernelRequest) -> KernelResponse:
    response = await litellm.acompletion(**kwargs)
```

Returns a fully populated `KernelResponse` with `text`, `tool_calls`, telemetry fields.

**Tool call extraction** (non-streaming):

```python
tool_calls = [
    {
        "id": getattr(tc, "id", f"call_{i}"),
        "type": "function",
        "function": {
            "name": tc.function.name,
            "arguments": tc.function.arguments,
        },
    }
    for i, tc in enumerate(choice.tool_calls)
]
```

### Streaming: `generate_stream()`

Used by the main ReAct loop via `StreamHandler.stream_response()`.

```python
async def generate_stream(self, request: KernelRequest):
    response = await litellm.acompletion(**kwargs)  # Returns async iterator
    async for chunk in response:
        yield ("thinking", chunk) or ("agent", chunk) or telemetry_dict
```

This is an async generator that yields three types of items:

| Yield Type | Format | Meaning |
| --- | --- | --- |
| Thinking chunk | `("thinking", text)` | Out-of-band reasoning content |
| Agent chunk | `("agent", text)` | Visible model output |
| Telemetry | `{dict}` | Final yield: timing, token counts, assembled tool calls |

#### Thinking Detection

The kernel checks two attributes for thinking content:

```python
thinking_chunk = getattr(delta, "reasoning_content", None) or getattr(delta, "thinking", None)
```

- `reasoning_content`: Standard LiteLLM attribute for reasoning tokens.
- `thinking`: Ollama-specific attribute when `think=True` is set.

#### Streaming Tool Call Assembly

Tool calls arrive as incremental deltas across multiple chunks. The kernel accumulates them in `tool_calls_buffer: dict[int, dict]`:

```text
Chunk 1: {index: 0, id: "call_abc", function: {name: "read_file", arguments: ""}}
Chunk 2: {index: 0, function: {arguments: '{"path":'}}
Chunk 3: {index: 0, function: {arguments: ' "src/main'}}
Chunk 4: {index: 0, function: {arguments: '.py"}'}}
```

The buffer is keyed by `index`. Each chunk appends to the existing entry's `name` and `arguments` strings.

#### The Ollama Parallel Tool Call Bug Fix

```python
# Fix LiteLLM/Ollama bug where multiple parallel tool calls all get index=0
if (
    idx in tool_calls_buffer
    and tc_id
    and tool_calls_buffer[idx].get("id") != tc_id
):
    idx = max(tool_calls_buffer.keys()) + 1
```

Some Ollama models emit all parallel tool calls with `index=0`. When the kernel detects a new `tool_call_id` at an already-occupied index, it re-indexes the call to `max_index + 1`. Without this fix, parallel tool calls would clobber each other.

---

## How the ReAct Loop Uses the Kernel

The foreground loop and background agents construct `KernelRequest` with different policy-specific parameters:

### 1. Main Loop Iteration

```python
request_kwargs = dict(
    messages=loop_messages,
    model=self.citrine_model,
    max_output_tokens=self.max_output_tokens,
    context_window=self.context_window,
    temperature=self.chat_temperature,
    enable_thinking=self.enable_model_thinking,
    tools=self.tool_registry.get_litellm_tools() if not budget_exhausted else None,
)
```

- `tools` is set to `None` when the budget is exhausted, structurally preventing tool calls.
- All parameters come from `self.kernel.config` (loaded once at agent init).
- The request is passed to `StreamHandler.stream_response()`, which calls `kernel.generate_stream()`.

### 2. DreamLoop

```python
request = KernelRequest(
    messages=[{"role": "user", "content": prompt}],
    model=self.model,
    max_output_tokens=self.max_output_tokens,
    context_window=self.kernel.config.get("context_window", 8192),
    enable_thinking=True,
    temperature=self.dreamer_temperature,
    tools=tools,
)
```

- `enable_thinking=True` — the dreamer reasons through consolidation.
- Higher temperature (0.7 default) for more creative synthesis.
- Custom tools defined inline (not from the tool registry).

---

## Configuration Reference

For all configuration options related to the Kernel (including LLM backend, generation parameters, timeouts, and Ollama-specific advanced options), please see the unified **[Configuration Guide](CONFIG.md)**.

---

## Design Decisions & Rationale

### Why LiteLLM instead of direct API calls

LiteLLM provides:

- **Model-agnostic interface**: Same `acompletion()` call works for Ollama, Gemini, OpenAI, vLLM, and dozens of other backends.
- **Built-in token counting**: `litellm.token_counter()` and `litellm.trim_messages()` handle tokenizer loading.
- **Streaming normalization**: Different backends have different streaming formats. LiteLLM normalizes them into consistent `delta` objects.

The cost is a dependency, but the alternative — maintaining separate HTTP clients for each backend — would be significantly more code and more fragile.

### Why `KernelRequest` is a Pydantic model

Pydantic validation catches misconfigurations at construction time rather than deep in an API call. A missing `context_window` or wrong type `temperature` fails immediately with a clear error, not as a cryptic LiteLLM exception.

### Why the kernel doesn't own prompt assembly

The kernel is deliberately stateless between calls. It doesn't know about chat history, turn boundaries, tool budgets, or context hygiene. This separation means:

- The ReAct loop can swap backends without changing any loop logic.
- The DreamLoop can use the same kernel with completely different prompt strategies.
- Testing the kernel is trivial — just construct a `KernelRequest` and check the response.

### Why `generate_stream()` yields tuples instead of a custom type

Tuples are cheap, unambiguous, and easy to destructure. The two-element `("kind", "text")` format maps directly to the `StreamHandler.dispatch_event(kind, text)` signature. A custom dataclass would add overhead and ceremony for no benefit.

### Why the telemetry dict is yielded last

The final yield from `generate_stream()` is a `dict` (not a tuple). This creates a clean protocol:

```python
async for chunk in self.kernel.generate_stream(request):
    if isinstance(chunk, dict):
        telemetry_data = chunk  # Last item, always
        continue
    kind, text = chunk  # All other items
```

The `StreamHandler` knows the stream is done when it sees the dict. No sentinel values, no separate callbacks, no out-of-band channels.

### Why `api_key` defaults to `"dummy"` for OpenAI backend

Local OpenAI-compatible servers (vLLM, LocalAI, llama.cpp server) typically don't require authentication, but LiteLLM's OpenAI provider validates that `api_key` is present. The adapter reads `OPENAI_API_KEY` from the environment when available, falling back to `"dummy"` for local servers. This covers both real OpenAI API usage and unauthenticated local deployments without configuration friction.
