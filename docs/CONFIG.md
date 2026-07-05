# Configuration

> Citrine's unified configuration reference — every tunable, where it's consumed, and what it controls.

## Overview

All of Citrine's runtime behavior is controlled by a single YAML file: `.citrine/config.yaml`. There is no secondary config, no environment variables (except for opt-in overrides), and no CLI flags that change core behavior.

The config system uses a **two-file architecture**:

| File | Role | Committed to Git? |
| --- | --- | --- |
| `.citrine/config.default.yaml` | Canonical defaults template. Shared by all contributors. | ✅ Yes |
| `.citrine/config.yaml` | Your local runtime config. Auto-generated on first run. | ❌ No (gitignored) |

On first run, if `config.yaml` doesn't exist, the config loader copies `config.default.yaml` into place automatically. This means:

- **Fresh clones work immediately** — no manual config setup needed.
- **Local tweaks stay local** — model names, ports, temperatures never pollute git history.
- **New defaults for everyone** are added by editing `config.default.yaml` and committing.

The config system makes three opinionated decisions:

1. **Single source of truth.** One file, one schema. Every subsystem reads from the same YAML. No scattered `.env` files, no JSON configs, no database-backed settings.

2. **Sensible defaults everywhere.** Every `config.get()` call has a fallback value. Citrine boots correctly with an empty config file — the defaults produce a working system targeting Ollama on localhost.

3. **Template + override split.** The committed template (`config.default.yaml`) defines defaults; the gitignored runtime file (`config.yaml`) holds your personal overrides.

---

## The Config Loader ([config.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/config.py))

A module-level singleton with lazy loading and dot-path access:

```python
from src.core import config as citrine_config

# Nested access via dot notation
citrine_config.get("memory.semantic.max_indexed_files", 500)
citrine_config.get("kernel.chat_temperature", 0.5)
citrine_config.get("tts.samplerate", 24000)
```

### How It Works

```python
_CITRINE_DIR = _WORKSPACE_ROOT / ".citrine"
_CONFIG_PATH = _CITRINE_DIR / "config.yaml"
_DEFAULT_CONFIG_PATH = _CITRINE_DIR / "config.default.yaml"
_cache: dict | None = None

def _ensure_config() -> None:
    """Copy config.default.yaml → config.yaml if missing."""
    if _CONFIG_PATH.exists():
        return
    if _DEFAULT_CONFIG_PATH.exists():
        shutil.copy2(_DEFAULT_CONFIG_PATH, _CONFIG_PATH)

def _load() -> dict:
    global _cache
    if _cache is None:
        _ensure_config()  # Auto-generate on first run
        _cache = yaml.safe_load(open(_CONFIG_PATH)) or {}
    return _cache

def get(dotpath: str, default: Any = None) -> Any:
    cfg = _load()
    for k in dotpath.split("."):
        cfg = cfg.get(k) if isinstance(cfg, dict) else default
        if cfg is None: return default
    return cfg
```

| Function | Purpose |
| --- | --- |
| `get(dotpath, default)` | Walk nested dicts by splitting on `.`. Missing keys return `default`. |
| `raw()` | Return the full config dict for modules needing bulk access. |
| `reload()` | Clear cache and re-read from disk. Available but currently unused in production. |

### The Dual Access Pattern

Config is read two ways across the codebase:

| Pattern | Used By | Access |
| --- | --- | --- |
| `citrine_config.get("kernel.chat_temperature")` | Any module | Dot-path through the singleton |
| `self.kernel.config["chat_temperature"]` | ReAct agent, DreamLoop, UI widgets | Direct dict from `KernelAdapter.config` |

Both read the same YAML file. `KernelAdapter.__init__()` extracts `_raw["kernel"]` into `self.config` for convenience. All other modules use the `citrine_config.get()` singleton.

> [!IMPORTANT]
> The `KernelAdapter` also stores `self.full_config` (the entire YAML dict). This is available but rarely used directly — prefer `citrine_config.get()` for non-kernel reads.

---

## File Location & Backup

| Path | Purpose | In Git? |
| --- | --- | --- |
| `.citrine/config.default.yaml` | Canonical defaults template. Committed and shared. | ✅ |
| `.citrine/config.yaml` | Your local runtime config. Auto-generated from defaults on first run. | ❌ (gitignored) |
| `.citrine/.sys_backup/config.default.yaml` | Auto-backup of the template. `WorkspaceManager.ensure_critical_system_files()` syncs at boot. | ❌ |

### First-Run Auto-Generation

When `config.yaml` doesn't exist (fresh clone, or deleted), the config loader automatically copies `config.default.yaml` → `config.yaml` before reading it. A log message confirms the generation:

```
INFO:src.core.config:First run detected — created config.yaml from defaults.
```

### Backup System

The backup system protects `config.default.yaml` (the committed template):

1. **Boot restore**: If `.citrine/config.default.yaml` is missing but `.sys_backup/config.default.yaml` exists, the backup is restored.
2. **Boot backup**: If `.citrine/config.default.yaml` exists, it's copied to `.sys_backup/config.default.yaml`.

> [!NOTE]
> The user's local `config.yaml` is not backed up by the system — it can always be regenerated from `config.default.yaml` by deleting it and restarting Citrine.

---

## Complete Config Reference

### `kernel:` — LLM Backend & Generation

Controls the LLM transport layer, model selection, and generation parameters.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `backend` | str | `"ollama"` | [KernelAdapter](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/kernel_adapter.py#L38) | LLM provider: `ollama`, `gemini`, or `openai`. Determines how kwargs are prepared. |
| `base_url` | str | `"http://127.0.0.1:11434"` | [KernelAdapter](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/kernel_adapter.py#L47) | API endpoint. Ollama strips `/v1` automatically. |
| `citrine_model` | str | *(required)* | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L70), [DreamLoop](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/dream_loop.py#L23), UI widgets | Model name for all generation. Backend prefix added automatically. |
| `model_embedding` | str | `"nomic-embed-text:latest"` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L35) | Embedding model for vector search. |
| `context_window` | int | `65536` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L71), history trimming, DreamLoop | Total context budget in tokens. Drives all trimming/clearing math. |
| `max_output_tokens` | int | `32768` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L72), [DreamLoop](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/dream_loop.py#L24) | Max generation tokens per request. Also sets Ollama's `num_predict`. |
| `timeout_seconds` | int | `300` | [KernelAdapter](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/kernel_adapter.py#L48) | Per-request network timeout. |
| `chat_temperature` | float | `0.5` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L79) | Temperature for the main agent loop. |
| `dreamer_temperature` | float | `0.7` | [DreamLoop](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/dream_loop.py#L25) | Temperature for background consolidation. Higher for creative synthesis. |
| `enable_model_thinking` | bool | `true` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L73) | Passes `think=True` to Ollama for out-of-band reasoning. |
| `turn_tool_budget` | int | `15` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L77) | Soft tool budget (UI-facing). Hard cutoff is `2×` this value. |
| `turn_max_iterations` | int | `20` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L78) | Max ReAct loop round-trips per turn. Independent safety valve. |

#### `kernel.advanced_options:` — Ollama-Specific

Merged directly into LiteLLM kwargs. Only applied when `backend: ollama`.

| Key | Type | Default | Effect |
| --- | --- | --- | --- |
| `num_keep` | int | `256` | Tokens kept fixed in Ollama's context cache across generations. |
| `keep_alive` | int | `-1` | Model unload timeout. `-1` = never unload (prevents cold starts). |
| `seed` | int | `42` | Fixed random seed for reproducible generations. |

> [!WARNING]
> Hardware flags (GPU layers, thread counts, etc.) belong in the Ollama Modelfile, not here. Setting them in `advanced_options` causes VRAM thrashing when different models have different optimal GPU configurations.

---

### `verbose:` — Debug Output

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `verbose` | bool | `false` | [KernelAdapter](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/kernel/kernel_adapter.py#L40) | Enables `litellm.set_verbose` and disables `suppress_debug_info`. Prints raw LLM I/O to terminal. |

---

### `agent:` — ReAct Loop Internals

Tuning knobs for the agent execution loop, streaming UI, and context management.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `max_thinking_chars` | int | `8000` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L86) | Max chars preserved from thinking blocks in stuck-agent recovery. Larger models may benefit from more. |
| `final_response_chunk_size` | int | `30` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L87) | Char chunk size for fake-streaming `final_response` output. Affects perceived responsiveness. |
| `max_tool_result_chars` | int | `12000` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L88) | Base cap on tool output before truncation. Dynamically scaled by context window utilization. |
| `semantic_auto_inject_top_k` | int | `3` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L89) | Number of semantic memory results auto-injected into the system prompt per turn. |
| `compression_threshold_pct` | float | `0.5` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L90) | Context fullness % that triggers mid-session history compression (0.0–1.0). |
| `compression_compress_pct` | float | `0.7` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L91) | Fraction of oldest history to compress when triggered (0.0–1.0). |
| `stream_flush_ms` | int | `150` | [StreamHandler](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/streaming.py#L37) | Min interval (ms) between UI flushes during streaming. Lower = smoother but heavier. |
| `stream_telemetry_interval` | int | `10` | [StreamHandler](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/streaming.py#L38) | Every Nth chunk, recalculate tok/s during streaming. |
| `block_python_network` | bool | `true` | [sys_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/sys_ops.py#L126) | Enable network sandboxing via `unshare -rn` for `run_python_snippet`. |

---

### `memory:` — Memory Pipeline

Controls the DreamLoop, daemon, session management, and user profile.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `dream_idle_timeout` | int | `600` | [IdleDaemon](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/daemon.py#L113) | Seconds of absolute silence before the DreamLoop triggers. |
| `promotion_threshold` | int | `100` | [DreamLoop](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/dream_loop.py#L27) | Line count at which a staging file is flagged for Librarian promotion. |
| `wiki_enabled` | bool | `true` | [IdleDaemon](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/daemon.py#L135) | Enable workspace wiki generation during dream cycles. |
| `wiki_max_source_chars` | int | `15000` | [WorkspaceWikiLoop](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/wiki_loop.py#L31) | Max chars of source material fed to the wiki generator. |
| `staging_dirs` | list | `[tools, domain, workflows]` | [MemoryScribe](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/memory_scribe.py#L30), DreamLoop | Subdirectories under `.citrine/memory/` scanned for knowledge files. |
| `repeat_intercept_threshold` | int | `2` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L82) | Consecutive identical tool-call sequences before stagnant loop detection fires. |
| `daemon_check_interval` | int | `10` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L251) | Seconds between daemon polling cycles. |
| `stale_lock_timeout` | int | `3600` | [IdleDaemon](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/daemon.py#L47) | Age (seconds) at which a `.dream_lock` is auto-cleared. |
| `user_profile_max_chars` | int | `4096` | [memory_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/memory_ops.py#L207) | Hard cap on `USER.md` character count. Forces curation over accumulation. |
| `session_search_limit` | int | `5` | [memory_ops.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/builtin/memory_ops.py#L59) | Max FTS results from `session_manager search`. |
| `exit_summary_max_chars` | int | `60000` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L520) | Max chars of session history fed to the exit summarizer. |

#### `memory.semantic:` — Semantic Search

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `max_indexed_files` | int | `500` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L53) | File cap for indexing. Large monorepos need higher values. |
| `embedding_batch_size` | int | `50` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L54) | Chunks per embedding API call. Balances memory vs speed. |
| `default_top_k` | int | `5` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L55) | Default results from explicit `codebase_search` semantic mode. |
| `indexed_extensions` | list | `[".py", ".md"]` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L56) | File types indexed. Add `.js`, `.ts`, `.rs` for non-Python projects. |
| `result_display_max_chars` | int | `1500` | [SemanticSearchManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/memory/semantic_search.py#L58) | Max chars shown per search result. |

---

### `murmurs:` — Ambient Idle Thoughts

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `enabled` | bool | `true` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L647) | Enable ambient murmurs when the UI is idle. |
| `tts` | bool | `false` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L690) | Speak murmurs aloud via TTS engine. |
| `check_interval` | float | `60` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L206) | Seconds between murmur timer checks. |
| `idle_threshold` | int | `180` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L652) | Seconds of UI inactivity before a murmur plays. |

Murmurs are read from a separate file: `.citrine/murmurs.yaml`. The config section only controls timing and toggle — the actual text content lives in the murmurs file.

---

### `tts:` — Text-to-Speech

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `voice` | str | `"af_heart"` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L39) | Voice model. Options: `af_bella`, `af_sarah`, `af_heart`. |
| `speed` | float | `1.2` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L40) | Playback speed multiplier. |
| `device` | str | `"cpu"` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L41) | Compute device. `"cuda"` for GPU acceleration. |
| `lang_code` | str | `"a"` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L42) | Language code. `"a"` = American English, `"b"` = British. |
| `torch_threads` | int | `4` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L43) | CPU threads for TTS generation. Too high starves the UI. |
| `samplerate` | int | `24000` | [tts_engine.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/tts_engine.py#L44) | Audio playback sample rate. Must match model output. |

---

### `workspace:` — Workspace Indexing

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `ignore_dirs` | list | `[.git, node_modules, .citrine, __pycache__, venv, .venv]` | [WorkspaceManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/core/workspace.py#L66) | Directories excluded from `FILE_TREE.md` generation. |

---

### `mcp:` — MCP Transport

Controls the transport layer between the TUI process and the MCP tool server.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `transport` | str | `"stdio"` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L82) | Transport protocol: `"stdio"` (subprocess pipes) or `"sse"` (HTTP/SSE over TCP). |
| `managed` | bool | `true` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L83) | If true, Citrine spawns the MCP server subprocess. If false, connects to an external server. |
| `server_url` | str | `"http://127.0.0.1"` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L84) | Base URL for the SSE server endpoint. Only used when `transport: "sse"`. |
| `port` | int | `8000` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L85), [mcp_server.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_server.py#L75) | TCP port for the SSE server. |
| `connect_timeout` | int | `10` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L86) | Max seconds to wait for the SSE server to become available during startup. |
| `max_retries` | int | `5` | [MCPClientManager](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/tools/mcp_client.py#L87) | Number of connection retry attempts with exponential backoff. |

> [!NOTE]
> The `mcp.transport` setting only affects the out-of-process server connection. The in-process `_LegacyRegistryProxy` (used during boot before MCP connects) is always available regardless of transport.

> [!TIP]
> For distributed or multi-agent setups, set `transport: "sse"` and `managed: false`, then point `server_url` and `port` to the externally running MCP server. This decouples the TUI from tool execution entirely.

---

### `ui:` — User Interface

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `max_recent_tools` | int | `8` | [main.py](file:///mnt/860Evo/Projects/Citrine/Citrine-main/main.py#L110) | Max tool calls shown in the sidebar panel history. |

---

## The Full Config File

For reference, the annotated default [config.default.yaml](file:///mnt/860Evo/Projects/Citrine/Citrine-main/.citrine/config.default.yaml):

```yaml
kernel:
  backend: ollama
  base_url: http://127.0.0.1:11434
  citrine_model: ornith_9b_citrine:latest
  model_embedding: nomic-embed-text:latest
  context_window: 65536
  max_output_tokens: 32768
  timeout_seconds: 300
  chat_temperature: 0.5
  dreamer_temperature: 0.7
  enable_model_thinking: true
  turn_tool_budget: 15
  turn_max_iterations: 20
  advanced_options:
    num_keep: 256
    keep_alive: -1
    seed: 42

verbose: false

agent:
  max_thinking_chars: 8000
  final_response_chunk_size: 30
  max_tool_result_chars: 12000
  semantic_auto_inject_top_k: 3
  compression_threshold_pct: 0.5
  compression_compress_pct: 0.7
  stream_flush_ms: 150
  stream_telemetry_interval: 10
  block_python_network: true

murmurs:
  enabled: true
  tts: false
  check_interval: 60
  idle_threshold: 180

memory:
  dream_idle_timeout: 600
  promotion_threshold: 100
  wiki_enabled: true
  wiki_max_source_chars: 15000
  staging_dirs: [tools, domain, workflows]
  repeat_intercept_threshold: 2
  daemon_check_interval: 10
  stale_lock_timeout: 3600
  user_profile_max_chars: 4096
  session_search_limit: 5
  exit_summary_max_chars: 60000
  semantic:
    max_indexed_files: 500
    embedding_batch_size: 50
    default_top_k: 5
    indexed_extensions: [".py", ".md"]
    result_display_max_chars: 1500

tts:
  voice: "af_heart"
  speed: 1.2
  device: "cpu"
  lang_code: "a"
  torch_threads: 4
  samplerate: 24000

workspace:
  ignore_dirs: [.git, node_modules, .citrine, __pycache__, venv, .venv]

mcp:
  transport: "stdio"             # "stdio" or "sse"
  managed: true                  # Spawn server subprocess automatically?
  server_url: "http://127.0.0.1" # Base URL for SSE server
  port: 8000                     # TCP port for SSE server
  connect_timeout: 10            # Seconds to wait for SSE server readiness
  max_retries: 5                 # Connection retry attempts

ui:
  max_recent_tools: 8
```

---

## Tuning Guide

### For Larger Models (14B+)

```yaml
kernel:
  context_window: 131072        # Use the model's full window
  max_output_tokens: 65536
  turn_tool_budget: 25          # More tools = more complex tasks
  turn_max_iterations: 30

agent:
  max_thinking_chars: 16000     # Preserve more reasoning
  max_tool_result_chars: 24000  # Allow richer tool output
```

### For Smaller Models (3B–7B)

```yaml
kernel:
  context_window: 16384         # Small models struggle with large contexts
  max_output_tokens: 8192
  turn_tool_budget: 8           # Fewer tools = less confusion
  turn_max_iterations: 10
  enable_model_thinking: false  # Small models often produce noise in thinking

agent:
  max_thinking_chars: 2000
  max_tool_result_chars: 6000
  semantic_auto_inject_top_k: 1  # Inject less automatic context
```

### For Fast Iteration (Development)

```yaml
kernel:
  timeout_seconds: 60
  chat_temperature: 0.3         # More deterministic for debugging
  advanced_options:
    seed: 42                    # Reproducible outputs

memory:
  dream_idle_timeout: 120       # Dream faster during dev
  daemon_check_interval: 5

agent:
  stream_flush_ms: 50           # Smoother streaming
```

### For GPU-Accelerated TTS

```yaml
tts:
  device: "cuda"
  torch_threads: 1              # GPU handles it, no need for CPU threads
  speed: 1.0                    # Natural speed with GPU headroom
```

### For Large Monorepos

```yaml
memory:
  semantic:
    max_indexed_files: 2000
    embedding_batch_size: 100
    indexed_extensions: [".py", ".md", ".js", ".ts", ".rs"]

workspace:
  ignore_dirs: [.git, node_modules, .citrine, __pycache__, venv, .venv, dist, build, target]
```

### For SSE Transport (Local)

```yaml
mcp:
  transport: "sse"
  managed: true                  # Citrine spawns the server
  port: 8000
  connect_timeout: 10
  max_retries: 5
```

### For Remote/Distributed MCP Server

```yaml
mcp:
  transport: "sse"
  managed: false                 # Don't spawn — connect to external server
  server_url: "http://192.168.1.100"
  port: 8000
  connect_timeout: 15            # Higher timeout for network latency
  max_retries: 8
```

---

## Design Decisions & Rationale

### Why a single YAML file

Alternatives considered and rejected:

| Alternative | Problem |
| --- | --- |
| `.env` files | Flat key-value, can't represent nested structures like `memory.semantic`. |
| Multiple YAML files | Splits related config across files. Where does `dreamer_temperature` live — kernel.yaml or memory.yaml? |
| TOML | Valid choice, but YAML is more widely known and Python's `yaml.safe_load` is one line. |
| Database-backed | Overkill. Config changes ~once per setup, not per-request. |

### Why lazy loading with caching

The config is loaded on first access, not at import time. This means:

1. Modules can be imported without side effects (no file I/O at import).
2. Test code can set `_cache` directly without touching the filesystem.
3. The YAML is parsed exactly once per process — no redundant reads.

### Why defaults are at the call site, not in the schema

Every `config.get()` call carries its own default:

```python
config.get("agent.max_thinking_chars", 8000)
```

This is intentional. If defaults were centralized in a schema, you'd need to keep the schema in sync with every consumer. With call-site defaults:

- Each module is self-documenting — the default is visible right where it's used.
- Missing config keys degrade gracefully — the system never crashes because a new key wasn't added to an old config file.
- Adding new config keys is backward-compatible — old config files continue to work.

### Why `kernel:` config lives in `KernelAdapter.config` dict

The ReAct agent reads kernel config like `self.kernel.config["citrine_model"]` — direct dict access, not dot-path. This exists because:

1. The agent reads kernel config on *every iteration* (temperature, budget, model name). Dict lookup is faster than re-parsing a dot path.
2. The kernel was written before the `config.py` singleton existed. The pattern was kept because it works and is widely used.
3. The kernel needs `full_config` access for the `memory` section in DreamLoop. Storing it as a dict is natural.
