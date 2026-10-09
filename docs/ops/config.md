# Configuration

Citrine's configuration reference: every setting, its runtime consumer, and its operational effect.

## Overview

All system settings live in a single YAML file: `.citrine/config.yaml`. There are no hidden flags or required environment variables (except for third-party API keys).

We maintain a strict two-file convention:

| File | Role | Git Status |
| --- | --- | --- |
| `.citrine/config.default.yaml` | The canonical defaults template. | Committed to version control. |
| `.citrine/config.yaml` | Active local overrides. Auto-generated on first boot. | Ignored by Git (`.gitignore`). |

On first run, Citrine copies `config.default.yaml` to `config.yaml` if it does not already exist.

1. **Zero-Configuration Start:** Fresh checkouts boot out of the box against local Ollama without editing files.
2. **Local Overrides Stay Local:** Personal API keys, custom model endpoints, and local ports never leak into git history.
3. **Fallback Resiliency:** Every `config.get("path.to.key", default)` call specifies an inline default in code. Deleting your `config.yaml` simply resets the environment to defaults without crashing.

---

## Accessing Configuration in Code (`src/core/config.py`)

Configuration values are accessed using dot notation:

```python
from src.core import config as citrine_config

# Dot-notation query with explicit fallback
max_chars = citrine_config.get("memory.user_profile_max_chars", 4096)
temp = citrine_config.get("llm.chat_temperature", 0.5)
```

| Function | Description |
| --- | --- |
| `get(dotpath, default=None)` | Traverses nested dictionaries using dot notation. Returns `default` if the key is missing. |
| `raw()` | Returns the complete parsed configuration dictionary. |
| `reload()` | Clears in-memory caches and re-reads `.citrine/config.yaml` from disk. |
| `get_active_model(override_cfg=None)` | Canonical active model resolver. Evaluates `override_cfg`, `llm.citrine_model`, `citrine_model`, and system fallback defaults. |
| `resolve_backend_for_model(model_name, override_cfg=None)` | Deduces backend provider (`openai`, `anthropic`, `google`, `ollama`) from model name prefixes or configured `llm.backends` profiles. |

---

## Configuration Reference

### `llm:`: Inference Engine and Transport

Controls model endpoints, context limits, and generation parameters.

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `active_backend` | str | `"ollama"` | `LLMAdapter` | Active backend: `ollama`, `openrouter`, `gemini`, `openai`, or `llamacpp`. |
| `backend` | str | `"ollama"` | `config.py`, `LLMAdapter` | Legacy alias. Read only when `active_backend` is unset. |
| `custom_base_url` | str | `None` | `LLMAdapter` | Global endpoint override routing all requests to a custom URL. |
| `citrine_model` | str | `"qwen3.5_9b_citrine:latest"` | `LLMAdapter`, `ReActAgent` | Primary model identifier sent to LiteLLM. |
| `context_window` | int | `65535` | `history.py`, `turn_budget.py` | Maximum context token budget before compaction. |
| `max_output_tokens` | int | `32768` | `LLMAdapter` | Upper limit on generated tokens per request. |
| `timeout_seconds` | int | `300` | `LLMAdapter` | Network socket timeout per generation call. |
| `chat_temperature` | float | `0.5` | `ReActAgent` | Sampling temperature for the agent loop. |
| `enable_model_thinking` | bool | `true` | `LLMAdapter`, `streaming.py` | Enables test-time reasoning tokens (`<think>`) for supported models. |
| `max_retries` | int | `3` | `LLMAdapter` | Max retries on HTTP 429 rate limits or network drops. |
| `retry_delay` | float | `2.0` | `LLMAdapter` | Base delay (seconds) for exponential backoff. |

#### `llm.backends:`: Provider Profiles

Defines per-provider connection options and populates the Model Selector in the web UI:

```yaml
llm:
  active_backend: ollama
  backends:
    ollama:
      base_url: http://127.0.0.1:11434
      num_keep: 8192
      keep_alive: -1
      seed: 42
      models:
        - qwen3.5_9b_citrine:latest
        - ornith_1.5_9b_citrine:latest

    openrouter:
      api_key:                           # Optional; falls back to OPENROUTER_API_KEY in .env
      models:
        - z-ai/glm-5.3-flash
        - deepseek/deepseek-v4-flash-0731
        - minimax/minimax-m2.7
        - google/gemini-3.8-flash
        - openai/gpt-oss-120b
        - anthropic/claude-sonnet-4.5

    gemini:
      api_key:                           # Optional; falls back to GEMINI_API_KEY in .env
      models:
        - gemini-2.5-pro
        - gemini-2.5-flash

    openai:
      base_url: https://api.openai.com/v1# Point to custom endpoints (e.g. vLLM) if desired
      api_key:                           # Optional; falls back to OPENAI_API_KEY in .env
      models:
        - gpt-4o
        - o3-mini

    llamacpp:
      base_url: http://127.0.0.1:8080/v1
      cache_prompt: true
      seed: 42
      models: []
```

---

### `agent:`: Execution Loop and Budget Controls

Configures turn limits, context safety margins, and Human-in-the-Loop gating:

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `turn_tool_budget` | int | `15` | `TurnBudget` | Soft limit on tool executions per turn before injecting convergence notices. |
| `turn_hard_tool_budget` | int | `2 × turn_tool_budget` | `TurnBudget` | Hard limit stripping tools from requests to force final answers. Not in the default template; add it to override the doubled soft limit. |
| `turn_max_iterations` | int | `20` | `TurnBudget` | Maximum model round-trips allowed per turn. |
| `max_thinking_chars` | int | `8000` | `agent_loop.py` | Maximum characters preserved from thinking blocks during recovery turns. |
| `max_tool_result_chars` | int | `12000` | `SessionLog` | Maximum characters for tool output before archiving to disk. |
| `stream_flush_ms` | int | `150` | `StreamHandler` | Minimum interval (ms) between UI screen updates during streaming. |
| `stream_telemetry_interval` | int | `10` | `StreamHandler` | Recomputes the live tokens-per-second gauge every N chunks. The rate itself comes from estimated tokens of streamed text, not chunk counts. |
| `payload_token_threshold` | int | `2000` | `agent_loop.py`, `session_log.py` | Inputs exceeding this token size are auto-framed in `<context_document>` tags. |
| `gap_annotation_threshold_seconds` | int | `900` | `turn_bootstrap.py` | Idle time before annotating the prompt with elapsed time. |
| `block_python_network` | bool | `true` | `sys_ops.py` | Sandboxes `run_python_snippet` with network isolation (`unshare -rn`). |
| `gate_file_edits` | bool | `true` | `hitl.py` | Requires operator diff confirmation before writing files. |
| `gate_mcp_tools` | bool | `true` | `hitl.py` | Requires operator confirmation before running MCP tools. |
| `timezone` | str | `"local"` | `turn_bootstrap.py` | Timezone formatting for prompt anchors (`local`, `utc`, or IANA string). |

---

### `memory:`: Memory and Search

Controls the session timeline, SQLite FTS5 search, and user profile persistence:

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `git_versioning` | bool | `false` | `MemoryScribe` | Creates an atomic git commit in `.citrine/memory/` on every memory update. |
| `staging_dirs` | list | `[tools, domain, workflows]` | `MemoryScribe` | Subdirectories scanned when compiling `MEMORY.md`. The in-code fallback is `[domain, tools]`; the default template adds `workflows`. |
| `repeat_intercept_threshold` | int | `2` | `agent_loop.py`, `stagnation.py` | Consecutive identical tool-call sequences before loop detection fires. Lives under `memory:` for historical reasons. |
| `user_profile_max_chars` | int | `4096` | `user_profile_ops.py` | Hard limit on `USER.md` size to prevent prompt bloat. |
| `session_search_limit` | int | `5` | `session_ops.py` | Maximum turns returned by `search_past_sessions`. |

---

### `tts:`: Voice Synthesis

Configures local Kokoro neural text-to-speech:

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `enabled` | bool | `true` | `tts_engine.py` | Master switch enabling or disabling audio synthesis. |
| `provider` | str | `"kokoro"` | `tts_engine.py` | `kokoro` (local), `openrouter`, `openai`, or `elevenlabs`. |
| `voice` | str | `"af_heart"` | `tts_engine.py` | Kokoro voice or blend (`af_heart(1)+af_nicole(5)`); a voice name for OpenRouter/OpenAI; a voice ID for ElevenLabs. |
| `model` | str | `"tts-1"` | `tts_engine.py` | Cloud TTS model (`openai/tts-1` on OpenRouter, `eleven_multilingual_v2` on ElevenLabs). Ignored by Kokoro. |
| `api_base` | str | `""` | `tts_engine.py` | Custom base URL for OpenAI-compatible endpoints (Speaches, openedai-speech). |
| `auto_speak` | bool | `false` | `agent_loop.py` | Speaks responses automatically. Not in the default template. |
| `speed` | float | `1.2` | `tts_engine.py` | Playback speed multiplier. |
| `device` | str | `"cpu"` | `tts_engine.py` | Compute target: `"cpu"` or `"cuda"`. |
| `lang_code` | str | `"a"` | `tts_engine.py` | Language model code (`"a"` for American English, `"b"` for British). |
| `torch_threads` | int | `4` | `tts_engine.py` | CPU thread allocation for inference. |
| `samplerate` | int | `24000` | `tts_engine.py` | Audio output sample rate (Kokoro outputs 24kHz). |
| `split_pattern` | str | `"\\n+"` | `tts_engine.py` | Regex pattern for chunking long text blocks. |

---

### `workspace:`, `ui:`, `web:`, `murmurs:`, `mcp:`, and `verbose`

| Key | Type | Default | Consumer | Effect |
| --- | --- | --- | --- | --- |
| `workspace.ignore_dirs` | list | `[.git, node_modules, ...]` | `workspace.py` | Folders excluded from `FILE_TREE.md`. |
| `workspace.tree_max_depth` | int | `4` | `workspace.py` | Directory depth of `FILE_TREE.md`. Not in the default template. |
| `ui.theme` | str | `"tokyo-night"` | `theme.py` | Active TUI theme palette (11 options: `tokyo-night`, `rubedo`, `albedo`, `nigredo`, `smaragdina`, `catppuccin-mocha`, `nord`, `dracula`, `gruvbox-dark`, `rose-pine`, `one-dark`). |
| `ui.max_recent_tools` | int | `8` | `session_panel.py` | Max recent tool invocations shown in the UI sidebar. |
| `web.allowed_origins` | list | `[]` | `web.security` | Additional allowed origins for WebSocket and CORS validation. |
| `murmurs.enabled` | bool | `true` | `murmur_controller.py` | Enables ambient agent thoughts when idle. |
| `murmurs.tts` | bool | `false` | `murmur_controller.py` | Speaks ambient thoughts aloud via TTS. |
| `murmurs.check_interval` | int | `60` | `murmur_controller.py` | Seconds between idle-timer checks. |
| `murmurs.idle_threshold` | int | `180` | `murmur_controller.py` | Inactivity seconds before triggering a murmur. |
| `mcp.servers` | list | `[]` | `ToolRegistry` | Fallback MCP servers (`name`, `command`, `args`), used only when `.citrine/workspace.yaml` has no `mcp:` section. |
| `verbose` | bool | `false` | `LLMAdapter` | Top-level key. Turns on LiteLLM verbose logging and keeps its provider-catalog output visible. |

---

## Model Tuning Profiles

### High-Capacity Models (32B to 70B+)

```yaml
llm:
  context_window: 131072
  max_output_tokens: 32768
agent:
  turn_tool_budget: 25
  turn_max_iterations: 30
  max_thinking_chars: 16000
  max_tool_result_chars: 24000
```

### Compact Models (3B to 8B)

```yaml
llm:
  context_window: 16384
  max_output_tokens: 8192
  enable_model_thinking: false   # Disable if thinking channel produces rambling loops
agent:
  turn_tool_budget: 8
  turn_max_iterations: 10
  max_thinking_chars: 2000
  max_tool_result_chars: 6000
```

---

## Runtime Logging Separation (`src/core/boot.py`)

Citrine isolates diagnostic log streams by runtime:

- **Initialization:** `src.core.boot.setup_environment(runtime)` (`"tui"` or `"web"`) configures root file handlers, mutes ALSA audio driver errors, and strips verbose stdout handlers from third-party loggers (LiteLLM, Pydantic).
- **Log Targets:** Output writes to `.citrine/logs/<runtime>.log`:
  - Web server runs write to `.citrine/logs/web.log`.
  - TUI sessions write to `.citrine/logs/tui.log`.

---

## Environment Variables

| Variable | Default | Operational Effect |
| --- | --- | --- |
| `CITRINE_WORKSPACE_ROOT` | Current working directory (`cwd`) | Overrides the workspace directory where Citrine operates, stores `.citrine/`, and discovers project context. Resolved canonically via `src.core.paths.get_workspace_root()` / `WORKSPACE_ROOT`. |
| `OPENROUTER_API_KEY` | None | API key for OpenRouter inference routing. |
| `GEMINI_API_KEY` | None | API key for Google Gemini model inference. |
| `OPENAI_API_KEY` | None (`"dummy"` for unauthenticated local endpoints) | API key for the OpenAI backend. |
| `ELEVENLABS_API_KEY` | None | API key for the ElevenLabs TTS provider. |
