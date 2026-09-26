# Configuration

Citrine's configuration reference. Every setting, where it's used, and what it does.

## Overview

All of Citrine's settings live in a single YAML file: `.citrine/config.yaml`. There are no environment variables (except for API keys) and no CLI flags that change core behavior.

We use a two-file system:

| File | What it is | Committed to Git? |
| --- | --- | --- |
| `.citrine/config.default.yaml` | The template with all default values. | ✅ Yes |
| `.citrine/config.yaml` | Your local settings. Auto-generated on first run. | ❌ No (gitignored) |

When you run Citrine for the first time, it copies `config.default.yaml` to `config.yaml`.

- **Fresh clones work immediately.**
- **Local tweaks stay local.** Your API keys, model choices, and custom ports won't pollute git history.
- **New defaults** are added by editing `config.default.yaml` and committing it.

The config system follows three rules:

1. **One file.** Every part of the app reads from the same YAML. No scattered `.env` files or JSON configs.
2. **It works out of the box.** Every `config.get()` call has a fallback. You could delete the config file and Citrine would still boot cleanly using Ollama on localhost.
3. **Template and overrides.** The committed template defines the defaults; the gitignored file holds your personal tweaks.

---

## Reading Config (`config.py`)

You can read settings using dot notation:

```python
from src.core import config as citrine_config

citrine_config.get("memory.user_profile_max_chars", 4096)
citrine_config.get("kernel.chat_temperature", 0.5)
```

| Function | What it does |
| --- | --- |
| `get(dotpath, default)` | Walk nested dicts by splitting on `.`. Returns `default` if missing. |
| `raw()` | Returns the full dictionary. |
| `reload()` | Clears the cache and re-reads from disk. |

### Two ways to read

Code reads config in two ways:

| Pattern | Used By | Description |
| --- | --- | --- |
| `citrine_config.get("kernel.chat_temperature")` | Almost everywhere | Reads through the global object. |
| `self.kernel.config["chat_temperature"]` | ReAct agent, UI | Direct dictionary access for speed in hot loops. |

---

## Backups

We automatically back up `config.default.yaml` to `.citrine/.sys_backup/config.default.yaml`.
If you accidentally delete the template, Citrine will restore it on the next boot.

> [!NOTE]
> Your local `config.yaml` is *not* backed up. If you break it, just delete it and Citrine will generate a fresh one from the defaults.

---

## Config Reference

### `kernel:` — LLM Backend & Generation

Controls the LLM connection, model selection, and generation parameters.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `active_backend` | str | `"ollama"` | [KernelAdapter](src/kernel/kernel_adapter.py#L38) | Active LLM backend: `ollama`, `openrouter`, `gemini`, `openai`, or `llamacpp`. |
| `backend` | str | `"ollama"` | [KernelAdapter](src/kernel/kernel_adapter.py#L38) | Alias for `active_backend`. |
| `custom_base_url` | str | *(none)* | [KernelAdapter](src/kernel/kernel_adapter.py#L52) | Global URL override. Points all backends at a single endpoint. |
| `citrine_model` | str | *(required)* | [ReActAgent](src/agents/agent_loop.py#L70) | Model name for all generation. |
| `context_window` | int | `65536` | [ReActAgent](src/agents/agent_loop.py#L71) | Total context budget in tokens. |
| `max_output_tokens` | int | `32768` | [ReActAgent](src/agents/agent_loop.py#L72) | Max generation tokens per request. |
| `timeout_seconds` | int | `300` | [KernelAdapter](src/kernel/kernel_adapter.py#L48) | Network timeout. |
| `chat_temperature` | float | `0.5` | [ReActAgent](src/agents/agent_loop.py#L79) | Temperature for the agent loop. |
| `enable_model_thinking` | bool | `true` | [ReActAgent](src/agents/agent_loop.py#L73) | Enables reasoning/thinking tokens for supported models. |
| `max_retries` | int | `3` | [KernelAdapter](src/kernel/kernel_adapter.py) | Max retries on network or rate-limit errors. |
| `retry_delay` | float | `2.0` | [KernelAdapter](src/kernel/kernel_adapter.py) | Base delay between retries. |

#### `kernel.backends:` — Multi-Provider Configuration

The `backends` map groups provider-specific settings and populates the Model Selector in the Web UI.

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
| `ollama` | `base_url`, `num_keep`, `keep_alive`, `seed`, `models` | Local Ollama parameters. |
| `openrouter` | `api_key`, `models` | OpenRouter model list. |
| `gemini` | `api_key`, `models` | Google Gemini models. |
| `openai` | `base_url`, `api_key`, `models` | OpenAI or compatible endpoint parameters. |
| `llamacpp` | `base_url`, `cache_prompt`, `seed`, `min_p`, `top_k`, `models` | Local llama-server endpoint parameters. |

> [!TIP]
> API keys can be placed in `.env` or set directly under each backend's `api_key` field in `config.yaml`.

---

### `verbose:` — Debug Output

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `verbose` | bool | `false` | [KernelAdapter](src/kernel/kernel_adapter.py#L40) | Prints raw LLM I/O to the terminal. |

---

### `agent:` — ReAct Loop Internals

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `turn_tool_budget` | int | `15` | [ReActAgent](src/agents/agent_loop.py) | Soft tool budget. Triggers convergence notice. |
| `turn_hard_tool_budget` | int | `30` | [ReActAgent](src/agents/agent_loop.py) | Hard cutoff for tools. |
| `turn_max_iterations` | int | `20` | [ReActAgent](src/agents/agent_loop.py) | Max loop round-trips per turn. |
| `max_thinking_chars` | int | `8000` | [ReActAgent](src/agents/agent_loop.py) | Max thinking text preserved when recovering a stuck agent. |
| `max_tool_result_chars` | int | `12000` | [ReActAgent](src/agents/agent_loop.py) | Base cap on tool output before we archive it to disk. |
| `stream_flush_ms` | int | `150` | [StreamHandler](src/agents/streaming.py) | Min interval (ms) between UI flushes. |
| `stream_telemetry_interval` | int | `10` | [StreamHandler](src/agents/streaming.py) | Recalculate tokens/sec every Nth chunk. |
| `payload_token_threshold` | int | `2000` | [SessionLog](src/agents/session_log.py) | User messages above this threshold are framed as documents. |
| `gap_annotation_threshold_seconds` | int | `900` | [turn_bootstrap.py](src/agents/turn_bootstrap.py) | Inactive time before annotating the prompt with elapsed time. |
| `timezone` | str | `"local"` | [turn_bootstrap.py](src/agents/turn_bootstrap.py) | Timezone format (`local`, `utc`, or IANA name). |
| `block_python_network` | bool | `true` | [sys_ops.py](src/tools/builtin/sys_ops.py) | Enable network sandboxing for `run_python_snippet`. |
| `gate_file_edits` | bool | `true` | [ReActAgent](src/agents/agent_loop.py) | Require user approval before writing files. |
| `gate_mcp_tools` | bool | `true` | [ReActAgent](src/agents/agent_loop.py) | Require user approval before executing MCP tools. |

---

### `memory:` — Memory

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `staging_dirs` | list | `[tools, domain, workflows]` | [MemoryScribe](src/memory/memory_scribe.py#L30) | Directories scanned for the `MEMORY.md` index. |
| `repeat_intercept_threshold` | int | `2` | [ReActAgent](src/agents/agent_loop.py#L82) | Identical tool calls before stagnant loop detection fires. |
| `user_profile_max_chars` | int | `4096` | [memory_ops.py](src/tools/builtin/memory_ops.py#L207) | Hard cap on `USER.md` size. |
| `session_search_limit` | int | `5` | [memory_ops.py](src/tools/builtin/memory_ops.py#L59) | Max results from `search_past_sessions`. |
| `git_versioning` | bool | `false` | [MemoryScribe](src/memory/memory_scribe.py#L213) | Automatically create git commits for memory operations. |

---

### `mcp:` — External Tool Providers

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `servers` | list | `[]` | [ToolExecutor](src/tools/tool_executor.py#L187) | A list of server configurations (each with `name`, `command`, and `args`) that provide external tools. |

---

### `murmurs:` — Ambient Idle Thoughts

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `enabled` | bool | `true` | [main.py](main.py#L647) | Enable ambient murmurs when the UI is idle. |
| `tts` | bool | `false` | [main.py](main.py#L690) | Speak murmurs aloud. |
| `check_interval` | float | `60` | [main.py](main.py#L206) | Seconds between murmur timer checks. |
| `idle_threshold` | int | `180` | [main.py](main.py#L652) | Seconds of inactivity before a murmur plays. |

---

### `tts:` — Text-to-Speech

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `voice` | str | `"af_heart"` | [tts_engine.py](src/core/tts_engine.py#L39) | Voice model. |
| `speed` | float | `1.2` | [tts_engine.py](src/core/tts_engine.py#L40) | Playback speed multiplier. |
| `device` | str | `"cpu"` | [tts_engine.py](src/core/tts_engine.py#L41) | Compute device. `"cuda"` for GPU. |
| `lang_code` | str | `"a"` | [tts_engine.py](src/core/tts_engine.py#L42) | Language code (`"a"` for American, `"b"` for British). |
| `torch_threads` | int | `4` | [tts_engine.py](src/core/tts_engine.py#L43) | CPU threads for TTS generation. |
| `samplerate` | int | `24000` | [tts_engine.py](src/core/tts_engine.py#L44) | Audio sample rate. |

---

### `workspace:` — Workspace Indexing

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `ignore_dirs` | list | `[.git, node_modules, .citrine, venv, .venv]` | [WorkspaceManager](src/core/workspace.py#L77) | Directories excluded from `FILE_TREE.md`. |
| `tree_max_depth` | int | `4` | [WorkspaceManager](src/core/workspace.py#L78) | Max folder recursion for `FILE_TREE.md`. |

---

### `web:` — Web Subsystem

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `allowed_origins` | list | `[]` | [server.py](web/server.py#L76) | Additional allowed `Origin` headers for HTTP and WebSockets. |

---

### `ui:` — User Interface

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `theme` | str | `"tokyo-night"` | [theme.py](src/ui/theme.py#L266) | Active UI color scheme. |
| `max_recent_tools` | int | `8` | [main.py](main.py#L110) | Max tool calls shown in the sidebar. |

---

## The Full Config File

Here is the default [config.default.yaml](.citrine/config.default.yaml):

```yaml
kernel:
  backend: ollama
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

## Design Notes

### Why a single YAML file

`.env` files can't handle nested lists or dictionaries (like `memory.staging_dirs`). Multiple YAML files would force you to guess where a setting lives. YAML is clean, readable, and parses natively in Python.

### Why lazy loading

We don't parse the YAML until the first time `config.get()` is called. This means we can import the config module anywhere without triggering file I/O or crashing tests.

### Why defaults live in the code

Every `config.get()` call provides its own default (e.g., `config.get("agent.max_thinking_chars", 8000)`). If we kept all defaults in a central schema, we'd have to update two places every time we added a setting. By keeping defaults at the call site, the code documents itself, and old config files don't break when we add new features.
