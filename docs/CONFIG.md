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

## The Config Loader ([config.py](src/core/config.py))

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

```text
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
| `backend` | str | `"ollama"` | [KernelAdapter](src/kernel/kernel_adapter.py#L38) | LLM provider: `ollama`, `llamacpp`, `gemini`, or `openai`. Determines how kwargs are prepared. |
| `custom_base_url` | str | *(none)* | [KernelAdapter](src/kernel/kernel_adapter.py#L52) | Optional global override. When set, ignores the per-backend `base_url` below. Useful for pointing all backends at a single non-standard endpoint. |
| `citrine_model` | str | *(required)* | [ReActAgent](src/agents/agent_loop.py#L70), [DreamLoop](src/agents/dream_loop.py#L23), UI widgets | Model name for all generation. Backend prefix added automatically. |
| `model_embedding` | str | `"nomic-embed-text:latest"` | [SemanticSearchManager](src/memory/semantic_search.py#L35) | Embedding model for vector search. |
| `context_window` | int | `65536` | [ReActAgent](src/agents/agent_loop.py#L71), history trimming, DreamLoop | Total context budget in tokens. Drives all trimming/clearing math. |
| `max_output_tokens` | int | `32768` | [ReActAgent](src/agents/agent_loop.py#L72), [DreamLoop](src/agents/dream_loop.py#L24) | Max generation tokens per request. Also sets Ollama's `num_predict`. |
| `timeout_seconds` | int | `300` | [KernelAdapter](src/kernel/kernel_adapter.py#L48) | Per-request network timeout. |
| `chat_temperature` | float | `0.5` | [ReActAgent](src/agents/agent_loop.py#L79) | Temperature for the main agent loop. |
| `dreamer_temperature` | float | `0.7` | [DreamLoop](src/agents/dream_loop.py#L25) | Temperature for background consolidation. Higher for creative synthesis. |
| `enable_model_thinking` | bool | `true` | [ReActAgent](src/agents/agent_loop.py#L73) | Passes `think=True` to the Ollama backend to enable reasoning/thinking tokens for compatible models. (Native for `llamacpp`). |

#### `kernel.ollama_options:` — Ollama Backend

Read only when `backend: ollama`. Merged as top-level LiteLLM kwargs.

| Key | Type | Default | Effect |
| --- | --- | --- | --- |
| `base_url` | str | `"http://127.0.0.1:11434"` | Ollama API endpoint. Strips `/v1` suffix automatically. |
| `num_keep` | int | `8192` | Tokens pinned in Ollama's KV cache (covers identity + tool schemas). |
| `keep_alive` | int | `-1` | Model unload timeout. `-1` = never unload (prevents cold starts). |
| `seed` | int | `42` | Fixed random seed for reproducible generations. |

#### `kernel.llamacpp_options:` — Llama.cpp Backend

Read only when `backend: llamacpp`. Passed into `extra_body`, which `llama-server` receives as raw JSON payload fields.

| Key | Type | Default | Effect |
| --- | --- | --- | --- |
| `base_url` | str | `"http://127.0.0.1:8080/v1"` | llama-server API endpoint. Auto-appends `/v1` if missing. |
| `cache_prompt` | bool | `true` | Reuse KV cache for overlapping prompt prefixes (big speedup for repeated system prompts). |
| `seed` | int | `42` | Fixed random seed for reproducible generations. |
| `min_p` | float | *(server default)* | Minimum probability relative to the top token. |
| `top_k` | int | *(server default)* | Limits next token selection to the K most likely tokens. |
| `tfs_z` | float | *(server default)* | Tail Free Sampling threshold. |
| `typical_p` | float | *(server default)* | Locally Typical Sampling threshold. |
| `mirostat` | int | *(server default)* | 0=disabled, 1=Mirostat, 2=Mirostat 2.0. |
| `mirostat_tau` | float | *(server default)* | Target entropy for Mirostat. |
| `mirostat_eta` | float | *(server default)* | Learning rate for Mirostat. |

> [!WARNING]
> Hardware flags (GPU layers, thread counts, etc.) belong in the Ollama Modelfile or `llama-server` CLI args, not here. Setting them in config options causes VRAM thrashing when different models have different optimal GPU configurations.

> [!NOTE]
> The old `kernel.advanced_options` key is deprecated. The adapter will log a warning and fall back to it if the new backend-specific keys are missing.

---

### `verbose:` — Debug Output

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `verbose` | bool | `false` | [KernelAdapter](src/kernel/kernel_adapter.py#L40) | Enables `litellm.set_verbose` and disables `suppress_debug_info`. Prints raw LLM I/O to terminal. |

---

### `agent:` — ReAct Loop Internals

Tuning knobs for the agent execution loop, streaming UI, and context management.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `turn_tool_budget` | int | `15` | [ReActAgent](src/agents/agent_loop.py#L77) | Soft tool budget (UI-facing). |
| `turn_hard_tool_budget` | int | `30` | [ReActAgent](src/agents/agent_loop.py#L77) | Hard cutoff for tools. Defaults to `2×` soft budget. |
| `turn_max_iterations` | int | `20` | [ReActAgent](src/agents/agent_loop.py#L78) | Max ReAct loop round-trips per turn. Independent safety valve. |
| `max_thinking_chars` | int | `8000` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L114) | Max chars preserved from thinking blocks in stuck-agent recovery. Larger models may benefit from more. |
| `final_answer_chunk_size` | int | `30` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L115) | Char chunk size for fake-streaming `final_answer` output. Affects perceived responsiveness. |
| `max_tool_result_chars` | int | `12000` | [ReActAgent](file:///mnt/860Evo/Projects/Citrine/Citrine-main/src/agents/agent_loop.py#L116) | Base cap on tool output before truncation. Dynamically scaled by context window utilization. |
| `semantic_auto_inject_top_k` | int | `3` | [ReActAgent](src/agents/agent_loop.py#L89) | Number of semantic memory results auto-injected into the system prompt per turn. |
| `stream_flush_ms` | int | `150` | [StreamHandler](src/agents/streaming.py#L37) | Min interval (ms) between UI flushes during streaming. Lower = smoother but heavier. |
| `stream_telemetry_interval` | int | `10` | [StreamHandler](src/agents/streaming.py#L38) | Every Nth chunk, recalculate tok/s during streaming. |
| `block_python_network` | bool | `true` | [sys_ops.py](src/tools/builtin/sys_ops.py#L126) | Enable network sandboxing via `unshare -rn` for `run_python_snippet`. |

---

### `memory:` — Memory Pipeline

Controls the DreamLoop, daemon, session management, and user profile.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `dream_idle_timeout` | int | `600` | [IdleDaemon](src/daemon.py#L113) | Seconds of absolute silence before the DreamLoop triggers. |
| `promotion_threshold` | int | `100` | [DreamLoop](src/agents/dream_loop.py#L27) | Line count at which a staging file is flagged for Librarian promotion. |
| `wiki_enabled` | bool | `true` | [IdleDaemon](src/daemon.py#L135) | Enable workspace wiki generation during dream cycles. |
| `wiki_max_source_chars` | int | `15000` | [WorkspaceWikiLoop](src/agents/wiki_loop.py#L31) | Max chars of source material fed to the wiki generator. |
| `wiki_max_retries` | int | `3` | [IdleDaemon](src/daemon.py) | Failed wiki generation attempts before the missing-wiki trigger is suppressed until `FILE_TREE.md` changes. |
| `staging_dirs` | list | `[tools, domain, workflows]` | [MemoryScribe](src/memory/memory_scribe.py#L30), DreamLoop | Subdirectories under `.citrine/memory/` scanned for knowledge files. |
| `repeat_intercept_threshold` | int | `2` | [ReActAgent](src/agents/agent_loop.py#L82) | Consecutive identical tool-call sequences before stagnant loop detection fires. |
| `daemon_check_interval` | int | `10` | [main.py](main.py#L251) | Seconds between daemon polling cycles. |
| `stale_lock_timeout` | int | `3600` | [IdleDaemon](src/daemon.py#L47) | Age (seconds) at which a `.dream_lock` is auto-cleared. |
| `user_profile_max_chars` | int | `4096` | [memory_ops.py](src/tools/builtin/memory_ops.py#L207) | Hard cap on `USER.md` character count. Forces curation over accumulation. |
| `session_search_limit` | int | `5` | [memory_ops.py](src/tools/builtin/memory_ops.py#L59) | Max FTS results from `query_past_sessions search`. |
| `git_versioning` | bool | `false` | [file_ops.py](src/tools/builtin/file_ops.py#L37) | Automatically create git commits for memory operations. |

#### `memory.semantic:` — Semantic Search

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `max_indexed_files` | int | `500` | [SemanticSearchManager](src/memory/semantic_search.py#L53) | File cap for indexing. Large monorepos need higher values. |
| `embedding_batch_size` | int | `50` | [SemanticSearchManager](src/memory/semantic_search.py#L54) | Chunks per embedding API call. Balances memory vs speed. |
| `default_top_k` | int | `5` | [SemanticSearchManager](src/memory/semantic_search.py#L55) | Default results from explicit `codebase_search` semantic mode. |
| `indexed_extensions` | list | `[".py", ".md"]` | [SemanticSearchManager](src/memory/semantic_search.py#L56) | File types indexed. Add `.js`, `.ts`, `.rs` for non-Python projects. |
| `result_display_max_chars` | int | `1500` | [SemanticSearchManager](src/memory/semantic_search.py#L58) | Max chars shown per search result. |

---

### `mcp:` — External Tool Providers

List of external MCP servers to launch as background processes on startup.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `servers` | list | `[]` | [ToolExecutor](src/tools/tool_executor.py#L187) | A list of server configurations (each with `name`, `command`, and optional `args`) that provide tools via the MCP stdio protocol. |

---

### `murmurs:` — Ambient Idle Thoughts

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `enabled` | bool | `true` | [main.py](main.py#L647) | Enable ambient murmurs when the UI is idle. |
| `tts` | bool | `false` | [main.py](main.py#L690) | Speak murmurs aloud via TTS engine. |
| `check_interval` | float | `60` | [main.py](main.py#L206) | Seconds between murmur timer checks. |
| `idle_threshold` | int | `180` | [main.py](main.py#L652) | Seconds of UI inactivity before a murmur plays. |

Murmurs are read from a separate file: `.citrine/murmurs.yaml`. The config section only controls timing and toggle — the actual text content lives in the murmurs file.

---

### `tts:` — Text-to-Speech

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `voice` | str | `"af_heart"` | [tts_engine.py](src/core/tts_engine.py#L39) | Voice model. Options: `af_bella`, `af_sarah`, `af_heart`. |
| `speed` | float | `1.2` | [tts_engine.py](src/core/tts_engine.py#L40) | Playback speed multiplier. |
| `device` | str | `"cpu"` | [tts_engine.py](src/core/tts_engine.py#L41) | Compute device. `"cuda"` for GPU acceleration. |
| `lang_code` | str | `"a"` | [tts_engine.py](src/core/tts_engine.py#L42) | Language code. `"a"` = American English, `"b"` = British. |
| `torch_threads` | int | `4` | [tts_engine.py](src/core/tts_engine.py#L43) | CPU threads for TTS generation. Too high starves the UI. |
| `samplerate` | int | `24000` | [tts_engine.py](src/core/tts_engine.py#L44) | Audio playback sample rate. Must match model output. |

---

### `workspace:` — Workspace Indexing

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `ignore_dirs` | list | `[.git, node_modules, .citrine, __pycache__, venv, .venv]` | [WorkspaceManager](src/core/workspace.py#L66) | Directories excluded from `FILE_TREE.md` generation. |

---

### `ui:` — User Interface

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `max_recent_tools` | int | `8` | [main.py](main.py#L110) | Max tool calls shown in the sidebar panel history. |

---

## The Full Config File

For reference, the annotated default [config.default.yaml](.citrine/config.default.yaml):

```yaml
kernel:
  backend: ollama
  # custom_base_url:                        # Optional global override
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
    num_keep: 8192
    keep_alive: -1
    seed: 42

verbose: false

agent:
  max_thinking_chars: 8000
  final_answer_chunk_size: 30
  max_tool_result_chars: 12000
  semantic_auto_inject_top_k: 3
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
