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
    └──► KernelResponse (non-streaming path, used by DreamLoop/compression)
              │
              └──► KernelAdapter.generate(request)
                        │
                        └──► litellm.acompletion(**kwargs)  ← Awaited, not streamed
```

---

## The Request/Response Contract

### `KernelRequest` ([schemas.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/schemas.py))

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
| `temperature` | Per-request temperature. The ReAct loop uses `chat_temperature`; compression uses `0.3`; DreamLoop uses `dreamer_temperature`. |
| `context_window` | The total context budget. Used for telemetry calculations, not directly passed to the model (Ollama gets it via `advanced_options`). |
| `enable_thinking` | When true, passes `think=True` to Ollama for out-of-band reasoning tokens. Only supported by compatible models. |
| `tools` | LiteLLM-format tool schemas (`{"type": "function", "function": {...}}`). `None` when budget is exhausted. |

> [!NOTE]
> `model` in the request is the *raw* name from config. The kernel's `_prepare_litellm_kwargs()` transforms it into the backend-specific format (e.g., `ornith_9b_citrine:latest` → `ollama_chat/ornith_9b_citrine:latest`). Callers never need to know the backend.

### `KernelResponse` ([schemas.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/schemas.py))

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

## The Kernel Adapter ([kernel_adapter.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/kernel_adapter.py))

### Initialization

```python
class KernelAdapter:
    def __init__(self, config_path: str = ".citrine/config.yaml"):
```

On init, the adapter:

1. Loads `config.yaml` and extracts the `kernel:` section.
2. Sets `litellm.suppress_debug_info` / `set_verbose` based on the global `verbose` flag.
3. Reads `backend`, `base_url`, and `timeout_seconds`.

The `full_config` (entire YAML) is stored alongside `config` (just the `kernel:` section). The ReAct agent reads from `self.kernel.config` to get model names, temperatures, budgets, etc.

### LiteLLM Cost Map Override

```python
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
```

This is set at import time, before LiteLLM is imported. It tells LiteLLM to accept unknown model names without looking them up in its cost database. Essential for local/custom models that don't exist in LiteLLM's registry.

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

- **`advanced_options` passthrough**: Ollama-specific kwargs like `num_keep`, `keep_alive`, and `seed` are merged directly into the LiteLLM kwargs dict. This is a flat merge — the key names must be valid LiteLLM/Ollama parameters.

#### Gemini Backend

```python
elif self.backend == "gemini":
    if "api_base" in kwargs:
        del kwargs["api_base"]
```

Gemini uses LiteLLM's built-in routing (API key from environment). The adapter only strips `api_base` since Gemini doesn't use custom base URLs.

#### OpenAI Backend

```python
elif self.backend == "openai":
    kwargs["api_base"] = self.base_url
    kwargs["api_key"] = "dummy"
```

For OpenAI-compatible endpoints (vLLM, LocalAI, etc.). The `api_key` is set to `"dummy"` since local servers typically don't require authentication but LiteLLM expects the parameter.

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

2. **`current_tokens`** (input token count): Tries `litellm.token_counter(model, messages)` first. If that returns `0` or fails, falls back to `len(str(messages)) / 4` — the crude 4-chars-per-token approximation.

> [!IMPORTANT]
> The `len(str(messages)) / 4` fallback is intentionally rough. It exists because LiteLLM's token counter can fail silently for unknown/local models. The approximation is conservative enough to prevent context overflows while being cheap to compute.

### Where Telemetry Goes

Token counts and timing flow through to:

- **`KernelResponse`** fields: `prompt_tokens`, `completion_tokens`, `context_limit`, `duration`.
- **Streaming telemetry dict**: The final yield from `generate_stream()` contains the same fields.
- **`TelemetryEmitter`** in the ReAct loop: Records per-iteration metrics to `{turn_dir}/{turn_id}_telemetry.jsonl`.
- **UI status bar**: Shows tokens/second during streaming, context utilization after each iteration.

---

## The Two Generation Paths

### Non-Streaming: `generate()`

Used by:

- **DreamLoop** — single-pass consolidation call.
- **History compression** — `_compress_history_if_needed()` in `agent_loop.py`.
- Any future one-shot LLM calls.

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

The ReAct loop constructs `KernelRequest` with carefully chosen parameters at three call sites:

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

### 2. History Compression

```python
request_kwargs = dict(
    messages=[{"role": "user", "content": prompt}],
    model=self.citrine_model,
    max_output_tokens=4096,
    context_window=self.context_window,
    temperature=0.3,
)
```

- No tools. Lower temperature (0.3) for factual, dense summaries.
- Uses `kernel.generate()` (non-streaming) since no UI feedback is needed.

### 3. DreamLoop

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

## The Config System ([config.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/config.py))

### Design

A module-level singleton with dot-path access. No class instantiation needed — just `import config` and call `config.get()`:

```python
from src.core import config as citrine_config

# Access nested values with dot notation
value = citrine_config.get("memory.semantic.max_indexed_files", 500)
temp = citrine_config.get("kernel.chat_temperature", 0.5)
dirs = citrine_config.get("workspace.ignore_dirs", [".git"])
```

### How It Works

```python
_cache: dict | None = None  # Module-level cache

def _load() -> dict:
    """Load and cache config YAML. Called once on first access."""
    global _cache
    if _cache is None:
        _cache = yaml.safe_load(open(_CONFIG_PATH)) or {}
    return _cache

def get(dotpath: str, default: Any = None) -> Any:
    """Walk nested dicts by splitting on dots."""
    cfg = _load()
    for k in dotpath.split("."):
        cfg = cfg.get(k) if isinstance(cfg, dict) else default
        if cfg is None: return default
    return cfg
```

**Key decisions:**

- **Lazy singleton**: The YAML file is loaded once on first `get()` call, then cached for the process lifetime. No startup cost if config is never accessed.

- **Dot-path traversal**: `"memory.semantic.max_indexed_files"` splits into `["memory", "semantic", "max_indexed_files"]` and walks the nested dict. Missing intermediate keys return `default` without crashing.

- **`reload()`**: Clears the cache and re-reads from disk. Available for hot-reloading config changes, though currently unused in production.

- **`raw()`**: Returns the full config dict for modules that need bulk access (like `KernelAdapter.__init__`).

### Dual Config Access Pattern

The kernel config is accessed two ways:

| Pattern | Used By | Access |
| --- | --- | --- |
| `config.get("kernel.chat_temperature")` | Any module via import | Dot-path, lazy-loaded singleton |
| `self.kernel.config["chat_temperature"]` | ReAct agent (via `KernelAdapter`) | Direct dict access on the kernel's `config` dict |

Both read from the same YAML file. The `KernelAdapter` pre-extracts `_raw["kernel"]` into `self.config` for convenience. Other modules (memory, daemon, tools) use the `config.get()` singleton directly.

---

## Configuration Reference

### `kernel:` section

| Key | Default | Effect |
| --- | --- | --- |
| `backend` | `ollama` | LLM backend: `ollama`, `gemini`, or `openai`. Determines how kwargs are prepared. |
| `base_url` | `http://127.0.0.1:11434` | API endpoint for the backend. |
| `citrine_model` | `ornith_9b_citrine:latest` | The model used for all agent generation and compression. |
| `model_embedding` | `nomic-embed-text:latest` | The model used for semantic search embeddings. |
| `context_window` | 65536 | Total context budget in tokens. Drives all trimming/clearing math and is passed as `num_ctx` to Ollama. |
| `max_output_tokens` | 32768 | Max generation tokens per request. Also sets Ollama's `num_predict`. |
| `timeout_seconds` | 300 | Per-request network timeout. |
| `chat_temperature` | 0.5 | Temperature for the main ReAct loop. |
| `dreamer_temperature` | 0.7 | Temperature for DreamLoop consolidation calls. |
| `enable_model_thinking` | true | Passes `think=True` to Ollama for out-of-band reasoning tokens. |
| `turn_tool_budget` | 15 | Soft tool budget (UI-facing). Hard budget is `2x`. |
| `turn_max_iterations` | 20 | Max ReAct loop iterations per turn. |

### `kernel.advanced_options:` (Ollama-specific)

| Key | Default | Effect |
| --- | --- | --- |
| `num_keep` | 256 | Tokens kept fixed in Ollama's context cache across generations. |
| `keep_alive` | -1 | Model unload timeout. `-1` = never unload (prevents cold starts between turns). |
| `seed` | 42 | Fixed random seed for more reproducible generations. |

> [!WARNING]
> Hardware flags (GPU layers, thread counts, etc.) belong in the Ollama Modelfile, not here. Setting them in `advanced_options` causes VRAM thrashing when different models have different optimal settings.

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

### Why `api_key = "dummy"` for OpenAI backend

Local OpenAI-compatible servers (vLLM, LocalAI, llama.cpp server) typically don't require authentication, but LiteLLM's OpenAI provider validates that `api_key` is present. Setting it to `"dummy"` satisfies the validation without requiring the user to configure a fake key in their environment.
