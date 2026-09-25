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
| `model` | Raw model name from config (e.g., `ornith_1.5_9b_citrine:latest`). The kernel adds the backend prefix. |
| `max_output_tokens` | Hard cap on generation length. Passed as both `max_tokens` and `num_predict` (Ollama). |
| `temperature` | Per-request temperature. The ReAct loop uses `chat_temperature`; background agents may use their own configured values. |
| `context_window` | The total context budget. Used for telemetry calculations and context management. |
| `enable_thinking` | When true, passes native thinking flags to the backend (`think=True` or `include_reasoning=True`) for out-of-band reasoning tokens. |
| `tools` | LiteLLM-format tool schemas (`{"type": "function", "function": {...}}`). `None` when budget is exhausted. |

> [!NOTE]
> `model` in the request is the *raw* name from config. The kernel's `_prepare_litellm_kwargs()` transforms it into the backend-specific format (e.g., `ornith_1.5_9b_citrine:latest` → `ollama_chat/ornith_1.5_9b_citrine:latest`). Callers never need to know the backend.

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
| `prompt_tokens` | Input token count. From LiteLLM `usage` if available, else estimated via `estimate_tokens(str(messages))`. |
| `completion_tokens` | Output token count. From LiteLLM `usage` if available, else `0`. |
| `backend` | Always `"litellm"`. Exists for future multi-backend support. |
| `tool_calls` | Normalized tool call list: `[{"id": "...", "type": "function", "function": {"name": "...", "arguments": "..."}}]`. |
| `context_limit` | The context window size used for this request. For UI display and telemetry. |
| `duration` | Wall-clock seconds for the LLM call. Measured with `time.perf_counter()`. |

### `TurnEvent` ([schemas.py](src/core/schemas.py))

Alongside the transport schemas, `schemas.py` defines the canonical dataclass for durable session logging and history serialization:

```python
@dataclass
class TurnEvent:
    kind: Literal["user", "assistant", "tool", "system_notice"]
    content: str
    timestamp: str
    turn: int
    name: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    unlocked_tools: list[str] | None = None
    elapsed_ms: int | None = None
    thinking: str | None = None
```

Every response, tool result, or system notice emitted during the turn is recorded as a `TurnEvent` in `SessionLog`, preserving complete fidelity across session restores.

---

## The Kernel Adapter ([kernel_adapter.py](src/kernel/kernel_adapter.py))

### Initialization

```python
class KernelAdapter:
    def __init__(self):
```

On init, the adapter:

1. Reads the shared configuration singleton (`citrine_config.raw()`) and extracts the `kernel:` section. Using the singleton ensures dynamic runtime updates (e.g. `config.reload()`) propagate immediately without stale caching.
2. Bootstraps environment variables via `load_dotenv()` if external provider keys (such as `OPENROUTER_API_KEY`) are not yet populated.
3. Sets `active_backend` (falling back to legacy `backend`, default `"ollama"`).
4. Sets `litellm.set_verbose` based on the global `verbose` flag.
5. Resolves `base_url` and backend options following a strict hierarchy:
   - `custom_base_url` (global override in config)
   - `kernel.backends.<backend>` block (new modular configuration)
   - Active backend's legacy options block (`f"{self.backend}_options.base_url"`)
   - Hardcoded default per backend:
     - `ollama`: `http://127.0.0.1:11434`
     - `llamacpp`: `http://127.0.0.1:8080/v1`
     - `openai`: `https://api.openai.com/v1`
6. Reads `timeout_seconds` (default 300).

`set_backend(backend: str)` enables dynamic backend switching at runtime, re-resolving base URLs, samplers, and credentials without reconstructing the adapter.

The `full_config` (entire YAML) is stored alongside `config` (just the `kernel:` section). The ReAct agent reads from `self.kernel.config` to retrieve model names, temperatures, budgets, and backend-specific samplers.

### Unified Thinking Flag Resolution (`_think_kwarg`)

```python
def _think_kwarg(self, request: KernelRequest) -> bool | None:
    if request.enable_thinking:
        return True
    if self.config.get("enable_model_thinking", False):
        return False
    return None
```

Different backends and local inference servers accept different parameters for reasoning channels. `_think_kwarg()` provides a 3-state resolution:

- **`True`**: Thinking is explicitly enabled for this request.
- **`False`**: The configured model is thinking-capable (`enable_model_thinking: true`), but this request deliberately turns thinking OFF (e.g., during stranded-agent recovery or terminal budget convergence). This forcibly prevents reasoning models from burying apologies inside thoughts.
- **`None`**: Thinking is not configured or not applicable, preventing parameter injection errors on standard models that reject thinking flags.

### Backend-Specific Preparation (`_prepare_litellm_kwargs`)

This method transforms a `KernelRequest` into the dict that gets splatted into `litellm.acompletion()`. The transforms are backend-specific:

#### Ollama Backend

```python
if self.backend == "ollama":
    # 1. Prefix the model name
    kwargs["model"] = f"ollama_chat/{model_name}"
    
    # 2. Strip /v1 from base URL (Ollama uses its native endpoint)
    if api_base.endswith("/v1") or api_base.endswith("/v1/"):
        api_base = api_base.replace("/v1", "").rstrip("/")
    kwargs["api_base"] = api_base
    
    # 3. Merge ollama_options directly into kwargs
    for k, v in ollama_opts.items():
        if k == "base_url": continue
        kwargs[k] = v
    
    # 4. Set num_predict (Ollama's max_tokens equivalent)
    kwargs["num_predict"] = request.max_output_tokens
    
    # 5. Enable or disable thinking
    think = self._think_kwarg(request)
    if think is not None:
        kwargs["think"] = think
```

**Key decisions:**

- **`ollama_chat/` prefix**: LiteLLM uses this prefix to route to the Ollama chat completion endpoint (vs. the raw generate endpoint). The adapter strips any existing `ollama/` or `ollama_chat/` prefix before re-adding to prevent double-prefixing.
- **`/v1` stripping**: If the user configured `base_url: http://localhost:11434/v1` (OpenAI-compatible), the adapter strips `/v1` because Ollama's native API routes without it.
- **`ollama_options` passthrough**: Ollama-specific kwargs from `kernel.ollama_options` (e.g. `num_keep`, `keep_alive`, `seed`) are merged directly into the LiteLLM kwargs dict. Falls back to deprecated `kernel.advanced_options` with a logged warning.

#### Gemini Backend

```python
elif self.backend == "gemini":
    model_name = request.model
    if not model_name.startswith("gemini/"):
        kwargs["model"] = f"gemini/{model_name}"
    if "api_base" in kwargs:
        del kwargs["api_base"]
    api_key = b_cfg.get("api_key") or os.environ.get("GEMINI_API_KEY")
    if api_key:
        kwargs["api_key"] = api_key
```

Gemini uses LiteLLM's built-in routing (`api_key` resolved from `kernel.backends.gemini.api_key` or `GEMINI_API_KEY` in the environment). The adapter auto-prefixes models with `gemini/` and strips `api_base` since Gemini routes directly to Google APIs.

#### OpenRouter Backend

```python
elif self.backend == "openrouter":
    model_name = request.model
    if not model_name.startswith("openrouter/"):
        kwargs["model"] = f"openrouter/{model_name}"
    if "api_base" in kwargs:
        del kwargs["api_base"]
    api_key = b_cfg.get("api_key") or os.environ.get("OPENROUTER_API_KEY")
    if api_key:
        kwargs["api_key"] = api_key

    # Reasoning tokens — only when the model is thinking-capable
    # AND the request hasn't forced thinking off (stranded recovery).
    if self.config.get("enable_model_thinking", False) and request.enable_thinking:
        kwargs["include_reasoning"] = True
```

LiteLLM natively routes `openrouter/*` models using `OPENROUTER_API_KEY` from `kernel.backends.openrouter.api_key` or the environment (auto-loaded from `.env`). The adapter auto-prefixes the model name with `openrouter/` if not already present. `api_base` is stripped since LiteLLM handles endpoint routing internally.

**Reasoning tokens:** When `enable_model_thinking` is `true` in config and the request has thinking enabled, the adapter passes `include_reasoning=True` as a top-level LiteLLM kwarg. LiteLLM normalizes the returned reasoning into `reasoning_content` on chunk deltas.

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
    extra.pop("base_url", None)

    think = self._think_kwarg(request)
    if think is not None:
        extra["think"] = think

    if extra:
        kwargs["extra_body"] = extra
```

The `llamacpp` backend interfaces with `llama-server`. It forces LiteLLM to use its OpenAI-compatible router by prefixing the model with `openai/`.

**Key behaviors:**

- **Auto-Correction**: If the user leaves the default Ollama port (`11434`) in their config, the kernel automatically corrects it to the standard `llama-server` port (`8080/v1`) and ensures the `/v1` suffix is present.
- **Backend-Specific Options (`llamacpp_options`)**: Samplers and server options (`min_p`, `top_k`, `tfs_z`, `typical_p`, `mirostat`, `cache_prompt`) are placed into `extra_body`, which LiteLLM passes directly in the JSON POST payload to `llama-server`.
- **Thinking Control**: Passes `"think": true` or `"think": false` in `extra_body` for `llama-server` instances run with `--jinja`. Recovery turns use `think=False` to lobotomize the think channel when recovering from infinite thought loops.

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

## Tool Parsing & Validation ([tool_parser.py](src/kernel/tool_parser.py))

Local reasoning models (DeepSeek R1, QwQ, Mythos/Hermes, etc.) frequently deviate from standard OpenAI function-calling formats by emitting XML wrappers or embedding tool invocations inside thought channels. [`src/kernel/tool_parser.py`](src/kernel/tool_parser.py) provides defensive validation, argument repair, and multi-tier XML extraction. All parsing patterns (code block shields, tool wrappers, Hermes functions and parameters) are pre-compiled at module level to eliminate regular expression compilation overhead during stream parsing, and argument deserialization/serialization utilizes `orjson` for fast SIMD C/Rust acceleration.

### JSON Argument Sanitization (`sanitize_json_arguments`)

```python
def sanitize_json_arguments(tool_calls: List[dict]) -> List[dict]:
```

Before dispatching tools, every tool call's `function.arguments` is validated:

- Ensures arguments are parseable JSON.
- If malformed (e.g. unescaped newlines or syntax errors from small models), replaces `arguments` with `"{}"` and attaches `_citrine_error` to the call dictionary.
- The dispatch loop in `ReActAgent` surfaces this error clearly to the model without crashing LiteLLM or Python on subsequent iterations.
- Operates on deep copies, preserving immutability of raw log structures.

### Self-Healing Multi-Tier XML Extraction (`extract_xml_tools`)

```python
def extract_xml_tools(
    agent_text: str,
    thinking_text: str,
    tool_calls: Optional[List[dict]] = None
) -> Tuple[Optional[List[dict]], str, str]:
```

When models do not use native function calling or accidentally output tool calls within `<think>` channels, `extract_xml_tools` scans both `agent_text` and `thinking_text` across defense shields and fallback tiers:

1. **Multiline Blockquote Shield**: Pre-filters tool patterns inside markdown blockquotes (`> ...`), traversing continuous preceding lines back to the previous blank line to shield against executing tool calls discussed or cited in quotes.
2. **Code Block Shield**: Generic tool execution (`tool_call`, `tool_code`, `tool`, `function_call`, `action`, etc.) within fenced markdown code blocks is strictly shielded against secondary prompt injection from code blocks or documentation examples. Only `final_answer` is permitted within markdown fences (accommodating reasoning models emitting terminal deliverables in code blocks).
3. **Tier 1 (Wrapper JSON)**: Matches wrapper tags (`<tool_call>`, `<tool_code>`, `<invoke>`, `<action>`, `<function_call>`, etc.) containing standard JSON payloads or flattened JSON (`{"action": "read_file", "path": "..."}`).
4. **Tier 2 (Hermes / Mythos XML)**: Matches `<function=name><parameter=key>value</parameter></function>` blocks used by Hermes-2/3 and fine-tuned Qwen models.
5. **Tier 3 (Generic XML)**: Parses nested parameter tags via `xml.etree.ElementTree` as structured key-value dictionaries.

**UI Presentation Protection**:
Recognized tool call wrapper tags are cleanly stripped from `agent_text` and `thinking_text` so terminal panels don't display raw tool syntax. Legitimate HTML/XML formatting emitted as part of the user-visible answer (such as `<b>` or `<example>`) is strictly preserved.

---

## Token Counting & Telemetry

### `_calculate_telemetry_metrics()`

Called before every generate/generate_stream to compute:

1. **`limit`** (context window): Tries `request.context_window` first, then `litellm.get_max_tokens(model)`, then hardcoded fallbacks (8192 for Qwen models, 4096 otherwise).

2. **`current_tokens`** (input token count): Delegates exclusively to `estimate_tokens(str(messages))` from `src.utils.llm_utils`.

> [!IMPORTANT]
> All token estimation routing must go through `llm_utils.estimate_tokens()` as the single source of truth (optimized with a pre-compiled translation deletion table for zero-overhead C-speed execution). The kernel no longer attempts to use `litellm.token_counter()` for per-message estimates, as it often fails silently for local models and caused discrepancies between budget projection and telemetry.

### Where Telemetry Goes

Token counts and timing flow through to:

- **`KernelResponse`** fields: `prompt_tokens`, `completion_tokens`, `context_limit`, `duration`.
- **Streaming telemetry dict**: The final yield from `generate_stream()` contains the same fields.
- **`TelemetryEmitter`** in the ReAct loop: Records per-iteration metrics to `{turn_dir}/{turn_id}_telemetry.jsonl`.
- **UI status bar**: Shows tokens/second during streaming, context utilization after each iteration.

---

## The Two Generation Paths

### Non-Streaming: `generate()`

Used by any one-shot, non-interactive call site. The foreground ReAct loop uses `generate_stream()`.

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

The kernel checks three delta attributes for thinking content:

```python
thinking_chunk = (
    getattr(delta, "reasoning_content", None)
    or getattr(delta, "thinking", None)
    or getattr(delta, "reasoning", None)
)
```

- `reasoning_content`: Standard LiteLLM attribute for DeepSeek R1 and OpenAI reasoning tokens.
- `thinking`: Ollama-specific attribute when `think=True` is enabled.
- `reasoning`: Emitted by certain OpenAI-compatible endpoints and proxies.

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

## Rate Limiting & Transport Retry Policy

When running multi-step research turns or hitting rate-limited upstream providers (such as OpenRouter admission control or remote OpenAI/Gemini endpoints), transport calls can encounter transient HTTP 429 rate limits, network connection resets, or API timeouts. `KernelAdapter` implements automatic retry with adaptive backoff to prevent sessions from crashing.

### Transient Error Handling

- **Retryable Errors:** `litellm.RateLimitError` (HTTP 429), `litellm.APIConnectionError`, `litellm.Timeout`, `TimeoutError`, and `ConnectionError`.
- **Fail-Fast Client Errors:** Non-transient errors such as `litellm.AuthenticationError` (invalid API keys) or `litellm.BadRequestError` (invalid parameters/payloads) are raised immediately on attempt 0 without retrying.

### Adaptive Backoff & Header Inspection (`_extract_retry_delay`)

Retry delays are calculated adaptively:

1. **`Retry-After` HTTP Header:** Inspects `error.headers` or `error.response.headers` for standard `Retry-After` seconds.
2. **Payload Regex Fallback:** If headers are unavailable, parses raw error messages (such as OpenRouter admission control JSON: `{"error": "Admission control...", "metadata": {"retry_after": 10}}`) using case-insensitive regex for `retry-after` / `retry_after`.
3. **Exponential Backoff:** If no explicit upstream delay is specified, defaults to exponential backoff: `min(retry_delay * (2 ** attempt), 30.0)`.
4. **Safety Cap:** All delays are clamped to a maximum of 30.0 seconds to prevent indefinite hangs.

### Stream vs. Non-Stream Execution

- **Non-Streaming (`generate`):** Wraps `litellm.acompletion` in an `attempt in range(max_retries + 1)` loop. Each transient failure logs a warning and awaits `asyncio.sleep(delay)` before retrying. If all retry attempts are exhausted without receiving a valid response, it explicitly raises `Exception("LiteLLM Transport Failure: Max retries exceeded without response")`.
- **Streaming (`generate_stream`):** Wraps the initial stream handshake in the retry loop. If rate limits occur before any chunks are yielded, the stream waits and retries cleanly. If a connection drops mid-stream after chunks have already been emitted, it immediately raises a `LiteLLM Transport Failure` to protect stream consistency and avoid fragmented re-generations.

Configured via `kernel.max_retries` (default `3`) and `kernel.retry_delay` (default `2.0`) in `.citrine/config.yaml`.

---

## How the ReAct Loop Uses the Kernel

The loop constructs a `KernelRequest` per iteration:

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
