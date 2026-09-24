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
citrine_config.get("memory.user_profile_max_chars", 4096)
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
| `self.kernel.config["chat_temperature"]` | ReAct agent, UI widgets | Direct dict from `KernelAdapter.config` |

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
| `active_backend` | str | `"ollama"` | [KernelAdapter](src/kernel/kernel_adapter.py#L38) | Active LLM backend: `ollama`, `openrouter`, `gemini`, `openai`, or `llamacpp`. |
| `backend` | str | `"ollama"` | [KernelAdapter](src/kernel/kernel_adapter.py#L38) | Backward-compatibility alias for `active_backend`. |
| `custom_base_url` | str | *(none)* | [KernelAdapter](src/kernel/kernel_adapter.py#L52) | Optional global override. When set, ignores the per-backend `base_url` below. Useful for pointing all backends at a single non-standard endpoint. |
| `citrine_model` | str | *(required)* | [ReActAgent](src/agents/agent_loop.py#L70), UI widgets | Model name for all generation. Backend prefix added automatically. |
| `context_window` | int | `65536` | [ReActAgent](src/agents/agent_loop.py#L71), history trimming | Total context budget in tokens. Drives all trimming/clearing math. |
| `max_output_tokens` | int | `32768` | [ReActAgent](src/agents/agent_loop.py#L72) | Max generation tokens per request. Also sets Ollama's `num_predict`. |
| `timeout_seconds` | int | `300` | [KernelAdapter](src/kernel/kernel_adapter.py#L48) | Per-request network timeout. |
| `chat_temperature` | float | `0.5` | [ReActAgent](src/agents/agent_loop.py#L79) | Temperature for the main agent loop. |
| `enable_model_thinking` | bool | `true` | [ReActAgent](src/agents/agent_loop.py#L73) | Enables reasoning/thinking tokens for compatible models (Ollama: `think=True`, llamacpp: `extra_body.think=True`, OpenRouter: `include_reasoning=True`). |
| `max_retries` | int | `3` | [KernelAdapter](src/kernel/kernel_adapter.py) | Maximum retry attempts on transient network or rate-limit (HTTP 429) errors. |
| `retry_delay` | float | `2.0` | [KernelAdapter](src/kernel/kernel_adapter.py) | Base exponential backoff delay in seconds between retries. |
| `backends` | dict | *(see below)* | [KernelAdapter](src/kernel/kernel_adapter.py), Web UI | Per-backend options and model lists used to populate the Web UI Model Selector. |

#### `kernel.backends:` — Multi-Provider Configuration

The `backends` map groups provider-specific configuration knobs and curated model lists. Pre-filling models here automatically organizes and populates the **Provider Selector** and **Model Selector** in the Web UI.

```yaml
kernel:
  active_backend: ollama
  backends:
    ollama:
      base_url: http://127.0.0.1:11434
      num_keep: 8192
      keep_alive: -1
      seed: 42
      models:
        - ornith_1.5_9b_citrine:latest
        - qwen3.5_9b_citrine:latest

    openrouter:
      api_key:                             # Optional. Falls back to OPENROUTER_API_KEY in .env
      models:
        - z-ai/glm-5.3-flash
        - deepseek/deepseek-v4-flash-0731
        - minimax/minimax-m2.7
        - google/gemini-3.8-flash
        - openai/gpt-oss-120b
        - anthropic/claude-sonnet-4.5

    gemini:
      api_key:                             # Optional. Falls back to GEMINI_API_KEY in .env
      models:
        - gemini-2.5-pro
        - gemini-2.5-flash

    openai:
      base_url: https://api.openai.com/v1  # Point to custom endpoints (e.g. vLLM) if desired
      api_key:                             # Optional. Falls back to OPENAI_API_KEY in .env
      models:
        - gpt-4o
        - o3-mini

    llamacpp:
      base_url: http://127.0.0.1:8080/v1
      cache_prompt: true
      seed: 42
      models: []
```

| Backend | Option Keys | Description |
| --- | --- | --- |
| `ollama` | `base_url`, `num_keep`, `keep_alive`, `seed`, `models` | Local Ollama parameters and model pool. Models pulled in Ollama are also automatically aggregated. |
| `openrouter` | `api_key`, `models` | OpenRouter model list. Automatically prefixes models with `openrouter/` and passes `include_reasoning=True` when thinking is enabled. |
| `gemini` | `api_key`, `models` | Direct Google Gemini models (`gemini/` prefix handled automatically). |
| `openai` | `base_url`, `api_key`, `models` | OpenAI or OpenAI-compatible endpoint parameters. |
| `llamacpp` | `base_url`, `cache_prompt`, `seed`, `min_p`, `top_k`, `models` | Local llama-server endpoint parameters and model pool. |

> [!TIP]
> API keys for remote providers (`OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`) can be placed in `.env` or set directly under each backend's `api_key` field in `config.yaml`.
>
> Legacy keys (`kernel.ollama_options` and `kernel.llamacpp_options`) remain fully supported as backward-compatible fallbacks.

---

### `verbose:` — Debug Output

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `verbose` | bool | `false` | [KernelAdapter](src/kernel/kernel_adapter.py#L40) | Enables `litellm.set_verbose`. Prints raw LLM I/O to terminal. |

---

### `agent:` — ReAct Loop Internals

Tuning knobs for the agent execution loop, streaming UI, and context management.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `turn_tool_budget` | int | `15` | [ReActAgent](src/agents/agent_loop.py) | Soft tool budget (UI-facing). Triggers convergence notice. |
| `turn_hard_tool_budget` | int | `30` | [ReActAgent](src/agents/agent_loop.py) | Hard cutoff for tools. Defaults to `2×` soft budget. |
| `turn_max_iterations` | int | `20` | [ReActAgent](src/agents/agent_loop.py) | Max ReAct loop round-trips per turn. Independent safety valve. |
| `max_thinking_chars` | int | `8000` | [ReActAgent](src/agents/agent_loop.py) | Max chars preserved from thinking blocks in stuck-agent recovery. |
| `max_tool_result_chars` | int | `12000` | [ReActAgent](src/agents/agent_loop.py) | Base cap on tool output before disk archival. |
| `stream_flush_ms` | int | `150` | [StreamHandler](src/agents/streaming.py) | Min interval (ms) between UI flushes during streaming. |
| `stream_telemetry_interval` | int | `10` | [StreamHandler](src/agents/streaming.py) | Recalculate tok/s every Nth chunk during streaming. |
| `payload_token_threshold` | int | `2000` | [SessionLog](src/agents/session_log.py) | Token threshold where large user messages are auto-framed with `<context_document>`. |
| `gap_annotation_threshold_seconds` | int | `900` | [turn_bootstrap.py](src/agents/turn_bootstrap.py) | Inactive wall-clock gap before annotating idle time to prevent tokenless time blindness. |
| `timezone` | str | `"local"` | [turn_bootstrap.py](src/agents/turn_bootstrap.py) | Timezone format for timestamps shown to the agent (`local`, `utc`, or IANA name). |
| `block_python_network` | bool | `true` | [sys_ops.py](src/tools/builtin/sys_ops.py) | Enable network sandboxing via `unshare -rn` for `run_python_snippet`. |
| `gate_file_edits` | bool | `true` | [ReActAgent](src/agents/agent_loop.py) | Require interactive user approval with syntax-highlighted diff preview before executing `write_file` and `multi_edit`. |
| `gate_mcp_tools` | bool | `true` | [ReActAgent](src/agents/agent_loop.py) | Require interactive user approval before executing any tool provided by an external MCP server. |

---

### `memory:` — Memory

Controls session search, the memory index, loop detection, and the user profile.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `staging_dirs` | list | `[tools, domain, workflows]` | [MemoryScribe](src/memory/memory_scribe.py#L30) | Subdirectories under `.citrine/memory/` scanned for the MEMORY.md index. |
| `repeat_intercept_threshold` | int | `2` | [ReActAgent](src/agents/agent_loop.py#L82) | Consecutive identical tool-call sequences before stagnant loop detection fires. |
| `user_profile_max_chars` | int | `4096` | [memory_ops.py](src/tools/builtin/memory_ops.py#L207) | Hard cap on `USER.md` character count. Forces curation over accumulation. |
| `session_search_limit` | int | `5` | [memory_ops.py](src/tools/builtin/memory_ops.py#L59) | Max FTS results from `search_past_sessions`. |
| `git_versioning` | bool | `false` | [file_ops.py](src/tools/builtin/file_ops.py#L37) | Automatically create git commits for memory operations. |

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
| `ignore_dirs` | list | `[.git, node_modules, .citrine, __pycache__, venv, .venv]` | [WorkspaceManager](src/core/workspace.py#L77) | Directories excluded from `FILE_TREE.md` generation. |
| `tree_max_depth` | int | `4` | [WorkspaceManager](src/core/workspace.py#L78) | Maximum folder recursion depth for `FILE_TREE.md` generation. |

---

### `web:` — Web Subsystem

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `allowed_origins` | list | `[]` | [server.py](web/server.py#L76) | Additional allowed `Origin` headers for HTTP REST requests and WebSocket connections (`localhost`, `127.0.0.1`, `::1` are always allowed). Cross-origin HTTP requests from other origins are rejected with HTTP 403 Forbidden, and WebSocket handshakes are closed with code 1008 (CSWSH and CSRF defense). |

---

### `ui:` — User Interface

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `theme` | str | `"tokyo-night"` | [theme.py](src/ui/theme.py#L266) | Active UI color scheme (`rubedo`, `albedo`, `nigredo`, `emerald-tablet`, `tokyo-night`, `catppuccin-mocha`, `nord`, `dracula`, `gruvbox-dark`, `rose-pine`, `one-dark-pro`). |
| `max_recent_tools` | int | `8` | [main.py](main.py#L110) | Max tool calls shown in the sidebar panel history. |

---

## The Full Config File

For reference, the annotated default [config.default.yaml](.citrine/config.default.yaml):

```yaml
kernel:
  backend: ollama
  # custom_base_url:                        # Optional global override
  citrine_model: ornith_9b_citrine:latest
  context_window: 65536
  max_output_tokens: 32768
  timeout_seconds: 300
  chat_temperature: 0.5
  enable_model_thinking: true
  max_retries: 3
  retry_delay: 2.0
  turn_tool_budget: 15
  turn_max_iterations: 20
  advanced_options:
    num_keep: 8192
    keep_alive: -1
    seed: 42

verbose: false

agent:
  max_thinking_chars: 8000
  max_tool_result_chars: 12000
  stream_flush_ms: 150
  stream_telemetry_interval: 10
  block_python_network: true
  gate_file_edits: true
  gate_mcp_tools: true

murmurs:
  enabled: true
  tts: false
  check_interval: 60
  idle_threshold: 180

memory:
  staging_dirs: [tools, domain, workflows]
  repeat_intercept_threshold: 2
  user_profile_max_chars: 4096
  session_search_limit: 5

tts:
  voice: "af_heart"
  speed: 1.2
  device: "cpu"
  lang_code: "a"
  torch_threads: 4
  samplerate: 24000

workspace:
  ignore_dirs: [.git, node_modules, .citrine, __pycache__, venv, .venv]

web:
  allowed_origins: []

mcp:
  servers: []

ui:
  theme: "tokyo-night"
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
```

### For Fast Iteration (Development)

```yaml
kernel:
  timeout_seconds: 60
  chat_temperature: 0.3         # More deterministic for debugging
  advanced_options:
    seed: 42                    # Reproducible outputs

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
workspace:
  ignore_dirs: [.git, node_modules, .citrine, __pycache__, venv, .venv, dist, build, target]
```

---

## Design Decisions & Rationale

### Why a single YAML file

Alternatives considered and rejected:

| Alternative | Problem |
| --- | --- |
| `.env` files | Flat key-value, can't represent nested structures like `memory.staging_dirs`. |
| Multiple YAML files | Splits related config across files. Where does `chat_temperature` live — kernel.yaml or memory.yaml? |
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
3. The kernel occasionally needs `full_config` access for cross-section reads. Storing it as a dict is natural.
