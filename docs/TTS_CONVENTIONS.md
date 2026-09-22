# TTS Conventions

> Citrine's text-to-speech subsystem — how text is normalized, synthesized, streamed, interrupted, and configured.

## Overview

Citrine uses [Kokoro TTS](https://github.com/hexgrad/kokoro) for real-time speech synthesis of agent responses. The subsystem is built on a **three-thread architecture**: the Textual UI thread enqueues text, a dedicated worker thread runs inference via `KPipeline`, and a dedicated player thread handles audio output via `sounddevice`.

The key design principle is **non-blocking speech**. The UI never waits for synthesis or playback. All TTS operations (`speak`, `flush`, `interrupt`) return immediately by delegating work to background threads via thread-safe queues.

---

## Architecture

```text
src/audio/
├── tts_engine.py    ← KokoroTTS: singleton engine, queue management, thread lifecycle
├── tts_parser.py    ← sanitize_text(): 19-stage normalization pipeline + pronunciation dict
├── tts_filter.py    ← TTSContentFilter: stateful code-fence filter for streaming chunks
├── stt_engine.py    ← LocalSTT: lazy singleton manager for speech-to-text
└── stt_server.py    ← Isolated daemon process running RealtimeSTT with Whisper

src/agents/
├── streaming.py     ← StreamHandler: real-time TTS buffering and panel transitions
└── agent_loop.py    ← ReAct loop: _speak() routing for final_answer and streaming callbacks

main.py              ← Lifecycle: ALSA suppression, shutdown on exit, interrupt on Escape, murmur TTS

.citrine/
├── config.yaml      ← tts: section (enabled, voice, speed, device, etc.)
└── pronunciations.yaml ← User pronunciation overrides (respelling + IPA bracket notation)
```

### Data Flow

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│                              CALLER THREADS (async)                          │
│                                                                              │
│  StreamHandler.stream_response()                                             │
│      │  tts_buffer accumulates agent chunks via TTSContentFilter             │
│      │  on panel transition or stream end → on_tts_speak(buffer)             │
│      │                                                                       │
│  ReActAgent._speak() (agent_loop.py)                                         │
│      │  sanitize_text(text) → tts.speak_raw(clean_text)                      │
│      │  invoked by on_tts_speak callback and _handle_final_answer            │
│      │                                                                       │
│  CitrineOS (main.py)                                                         │
│      │  on murmur → tts.speak(text)                                          │
│      │  on Escape → tts.interrupt()                                          │
│      │  on exit → tts.shutdown()                                             │
└──────┬───────────────────────────────────────────────────────────────────────┘
       │
       │ tts.speak() / tts.speak_raw() enqueues and returns immediately
       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                        WORKER THREAD ("TTS_Worker")                          │
│                                                                              │
│  text_queue.get()                                                            │
│      │                                                                       │
│      ├──► KPipeline(text, voice, speed, split_pattern)                       │
│      │        │                                                              │
│      │        ├──► yields (graphemes, phonemes, audio_chunk)                 │
│      │        │        for each chunk → audio_queue.put(audio_chunk)         │
│      │        │                                                              │
│      │        └──► checks _interrupt_event between chunks                    │
│      │                                                                       │
│      └──► polls _interrupt_event, _stop_event                                │
└──────┬───────────────────────────────────────────────────────────────────────┘
       │
       │ audio_queue
       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                        PLAYER THREAD ("TTS_Player")                          │
│                                                                              │
│  audio_queue.get()                                                           │
│      │                                                                       │
│      ├──► sounddevice.play(audio, samplerate=24000)                          │
│      │                                                                       │
│      ├──► polls sd.get_stream().active every 50ms                            │
│      │        if _interrupt_event → sd.stop() + break                        │
│      │                                                                       │
│      └──► catches device errors gracefully (no-audio environments)           │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Invocation Sites

TTS is invoked across four distinct modalities:

| Call Site | File | When | What Gets Spoken |
| :--- | :--- | :--- | :--- |
| **Streaming agent chunks** | [streaming.py](src/agents/streaming.py) | Buffered through `TTSContentFilter`, flushed on panel transitions or stream end | Agent speech during reasoning & direct answers |
| **`final_answer` response** | [agent_loop.py](src/agents/agent_loop.py) | In `_handle_final_answer` after tool completion | The deliverable final answer payload |
| **Murmurs** | [main.py](main.py) | During idle murmur playback | Murmur content (if `murmurs.tts` enabled) |
| **Web UI On-Demand** | [server.py](web/server.py) | On "Read" click via `POST /api/tts/stream` | Agent messages streamed sentence-by-sentence as NDJSON chunks |

> [!NOTE]
> When the agent generates a plain text response without calling tools, the speech is voiced in real-time as chunks stream through `StreamHandler`. The loop does *not* re-speak the plain text response at turn end, preventing double-playback. Conversely, `final_answer` content arrives inside a structured tool-call payload (which is not streamed as visible agent text), so `_handle_final_answer` explicitly routes it to `_speak()`.
> In the Web UI, `ReActAgent` runs with `enable_tts=False` to prevent host hardware playback. Speech is triggered on-demand via the "Read" button on `AgentMessage.tsx`. Playback across responses is coordinated via `stopAllTTS()` to guarantee mutual exclusion and prevent double-speak when reading subsequent turns.
> [!IMPORTANT]
> Both streaming and final-response paths run text through the same normalization pipeline (`sanitize_text()`), imported from [`tts_parser.py`](src/audio/tts_parser.py). There must be only **one** normalization pipeline. Never duplicate sanitization logic.

---

## The `KokoroTTS` Singleton ([tts_engine.py](src/audio/tts_engine.py))

### Lifecycle

```text
import time
│
├──► KokoroTTS() instantiated (module-level singleton: `tts = KokoroTTS()`)
│        loads config from .citrine/config.yaml
│        no heavy imports yet (torch, kokoro, sounddevice deferred)
│
├──► First tts.speak() call
│        _ensure_initialized() fires (once, with threading.Lock)
│        spawns TTS_Worker thread
│        spawns TTS_Player thread
│        TTS_Worker imports torch, numpy, sounddevice, kokoro (background)
│        TTS_Worker initializes KPipeline (model download/load)
│
├──► Subsequent speak() calls
│        sanitize_text() → split on \n\n → enqueue chunks
│
├──► Web on-demand requests (iter_synthesize_wav)
│        _ensure_pipeline() lazily initializes KPipeline
│        splits on sentences: r"(?<=[.!?;:])\s+|\n+"
│        yields (sentence, wav_bytes) incrementally (~350-400ms chunk 0)
│
├──► tts.interrupt() (Escape key)
│        sets _interrupt_event
│        drains both queues
│        calls sd.stop()
│
├──► tts.shutdown() (app exit)
│        sets _stop_event
│        drains queues
│        joins both threads (2s timeout)
│        calls sd.stop()
```

### Public API

| Method | Thread Safety | Effect |
| :--- | :--- | :--- |
| `speak(text)` | ✅ Any thread | Sanitizes text, splits on `\n\n`, enqueues chunks. Clears any prior interrupt. |
| `speak_raw(text)` | ✅ Any thread | Enqueues raw chunks directly, bypassing `sanitize_text()`. Used when caller already ran `sanitize_text()` (e.g., `ReActAgent._speak()`) to eliminate double-normalization overhead. |
| `flush()` | ✅ Any thread | Drains `text_queue` and `audio_queue`. Threads stay alive. |
| `interrupt()` | ✅ Any thread | Sets interrupt flag, flushes queues, calls `sd.stop()`. Both worker and player immediately skip pending work. |
| `shutdown()` | ✅ Any thread | Sets stop flag, flushes, joins threads, stops audio. Called once on app exit. |
| `synthesize_wav(text)` | ✅ Any thread | In-memory synthesis returning complete 16-bit PCM WAV bytes (used by monolithic `/api/tts`). |
| `iter_synthesize_wav(text, split_pattern)` | ✅ Any thread | Generator yielding `(sentence, wav_bytes)` incrementally using `r"(?<=[.!?;:])\s+\|\n+"` (~350–400ms time-to-first-chunk). |

### Lazy Initialization

Heavy dependencies (`torch`, `numpy`, `sounddevice`, `kokoro`) are imported **inside the worker thread**, not at module level. This is intentional:

1. **Startup speed**: The TUI launches instantly. `import torch` alone takes ~2 seconds.
2. **No-TTS environments**: If `tts.enabled = false` or `speak()` is never called, these libraries are never loaded at all.
3. **ALSA isolation**: `sounddevice` probes audio devices on import. Doing this on a background thread prevents ALSA error messages from corrupting the Textual rendering.

> [!NOTE]
> The `ctypes` ALSA error handler mute in [`src/core/boot.py`](src/core/boot.py) (`setup_environment()`, invoked at the very top of `main.py`) intercepts C-level ALSA log messages before they reach stderr. This is necessary because `sounddevice`/PortAudio emit chatty warnings about missing audio configs that would corrupt the TUI display. The mute is applied at process startup before any audio library is loaded.

### Interrupt Mechanism

The interrupt system uses a `threading.Event` (`_interrupt_event`) polled at three points:

1. **Worker thread** — checked before dequeuing and between audio chunks during generation. If set, the current `KPipeline` generator is abandoned.
2. **Player thread** — checked before playing and during the 50ms poll loop. If set mid-playback, calls `sd.stop()` for near-instant silence.
3. **`interrupt()` method** — sets the event, drains both queues, and calls `sd.stop()` for immediate hardware-level silence.

When a new `speak()` call arrives, it clears `_interrupt_event`, allowing speech to resume normally.

**Worst-case latency**: ~50ms (the polling interval in the player thread). In practice, audio stops within one poll cycle.

---

## The Normalization Pipeline ([tts_parser.py](src/audio/tts_parser.py))

### Why Normalization Matters

Raw LLM output contains constructs that Kokoro/Misaki cannot handle:

- Markdown formatting (`**bold**`, `` `code` ``, `# headers`)
- Emoji and Unicode symbols (🎯, •, →, ≥)
- Structural characters (`<`, `>`, `=`, `|`, `\`)
- Numbers in digit form (`1,234,567`)
- URLs, email addresses, hashtags
- Abbreviations that should be expanded (`e.g.`, `Dr.`)

Without normalization, Kokoro either crashes (on certain Unicode), produces garbage phonemes, or reads symbols literally ("asterisk asterisk bold asterisk asterisk").

### Stage Execution Order

The `sanitize_text()` function applies 19 transformations in a fixed sequence. **Order matters** — several stages depend on characters that later stages strip.

```text
 Stage │ What                                  │ Why This Order
───────┼───────────────────────────────────────┼────────────────────────────────────────
  1    │ Strip XML/HTML tags                   │ Remove <system>, <tool_result>, etc.
  2    │ Extract URLs, emails, #tags, @users   │ Must run BEFORE markdown strips # and @
  3    │ Strip markdown formatting              │ **bold** → bold, code blocks → "Code snippet"
  4    │ Strip emojis                           │ 🎯🔧💡 → ""
  5    │ Expand symbols                         │ ° → degrees, & → and, C++ → C plus plus
  6    │ Strip Kokoro-unsafe characters         │ After symbol expansion (don't strip ° & %)
  7    │ Expand abbreviations                   │ e.g. → for example, Dr. → Doctor
  8    │ Expand currencies                      │ $10.50 → ten dollars and fifty cents
  9    │ Expand percentages                     │ 15% → fifteen percent
  10   │ Expand fractions                       │ 1/2 → one half
  11   │ Expand times                           │ 3:30 PM → three thirty P M
  12   │ Expand units                           │ 5kg → 5 kilograms
  13   │ Expand ordinals                        │ 1st → first
  14   │ Expand large numbers                   │ 1,234,567 → one million...
  15   │ Expand years                           │ 2026 → twenty twenty six
  16   │ Replace Roman numerals                 │ Chapter VII → Chapter seven
  17   │ Apply pronunciation dictionary         │ daemon → daymon (must be LAST content transform)
  18   │ Replace underscores                    │ file_name → file name
  19   │ Normalize whitespace                   │ Collapse spaces, single \n → space
```

> [!WARNING]
> The pronunciation dictionary (stage 17) must execute **after** all other text transformations. If it runs earlier, expanded text like "for example" could match an override meant for the abbreviation. If it runs after whitespace normalization, word boundaries would be wrong.

### Critical Ordering Constraints

Three ordering constraints are load-bearing. Breaking them causes silent bugs:

1. **URLs/emails/hashtags before markdown** (stages 2→3): The markdown formatter strips `#` as part of `[*~`#]+`. If hashtags aren't expanded first,`#KokoroTTS` becomes `KokoroTTS` instead of `Kokoro TTS`. Similarly,`@` in emails gets caught by username expansion if emails aren't matched first.

2. **Symbol expansion before unsafe-char stripping** (stages 5→6): The degree symbol `°`, ampersand `&`, and caret `^` have spoken equivalents. They must be expanded before the unsafe-char regex removes them.

3. **Pronunciation dictionary last** (stage 17): Dictionary entries use `\b` word boundaries. Earlier transformations change word structure — abbreviation expansion converts `Dr.` to `Doctor`, number expansion converts digits to words. The dictionary must see the final text form.

### Performance: Precompiled Patterns

All regex patterns in the pipeline are compiled at **module load time**, not inside `sanitize_text()`:

```python
# Module level — compiled once
_EMOJI_PATTERN = re.compile("[" + ... + "]+", flags=re.UNICODE)
_UNSAFE_CHARS = re.compile(r"[#<=\\|•→←↑↓≥≤≠±×÷∞∑∏∫√∂∇∈∉⊂⊃∪∩]+")
_URL_PATTERN = re.compile(r"https?://[^\s<>\"')]+|www\.[^\s<>\"')]+", re.IGNORECASE)

# Pronunciation dictionary — compiled on first call, cached by mtime
_COMPILED_PATTERNS: list[tuple[re.Pattern, str]] = []
```

The pronunciation dictionary is the exception: it reads from a YAML file that the user may edit at runtime. Patterns are rebuilt only when the file's `mtime` changes (checked via `os.path.getmtime()`).

### Adding New Normalization Stages

When extending the pipeline:

1. Define the pattern as a **module-level constant** (`_NEW_PATTERN = re.compile(...)`).
2. Write a standalone expansion function (`def _expand_new_thing(text: str) -> str`).
3. Insert the call at the correct position in `sanitize_text()` — respect the three ordering constraints above.
4. Test the full pipeline:

   ```bash
   python -c "from src.audio.tts_parser import sanitize_text; print(sanitize_text('input with YOUR NEW PATTERN'))"
   ```

---

## The Pronunciation Dictionary ([pronunciations.yaml](.citrine/pronunciations.yaml))

### File Format

```yaml
# Simple respelling — Kokoro says the replacement string:
"daemon": "daymon"
"PyTorch": "pie torch"

# Kokoro bracket IPA notation — bypasses Misaki G2P entirely:
"Kokoro": "[Kokoro/kˈOkəɹO/]"
```

### How It Works

1. On the first `sanitize_text()` call, `get_pronunciations()` reads the YAML file.
2. Each key becomes a case-insensitive regex: `re.compile(r"\b{key}\b", re.IGNORECASE)`.
3. The patterns are cached in `_COMPILED_PATTERNS` with the file's `mtime` timestamp.
4. On subsequent calls, if the file hasn't changed (`mtime` matches), the cached patterns are reused.
5. If the file is edited, the next `sanitize_text()` call detects the mtime change and rebuilds all patterns.

### Two Override Strategies

| Strategy | Syntax | Use When |
| :--- | :--- | :--- |
| **Respelling** | `"word": "spoken form"` | The word's pronunciation is close to an English respelling. Quick and intuitive. |
| **IPA bracket notation** | `"word": "[word/IPA/]"` | You need precise phoneme control. Bypasses Misaki's G2P entirely, sending IPA directly to the Kokoro model. |

**Respelling examples:**

```yaml
"daemon": "daymon"       # /ˈdeɪmən/ — prevents "day-mon" misread
"CUDA": "koodah"         # /ˈkuːdɑː/ — prevents "see-you-dee-ay"
"ONNX": "onyx"           # /ˈɒnɪks/ — prevents letter-by-letter reading
```

**Bracket notation examples:**

```yaml
"Kokoro": "[Kokoro/kˈOkəɹO/]"  # Precise IPA with primary stress marked
```

### Word Boundary Semantics

All patterns use `\b` word boundaries, which means:

- `"API"` matches "the API works" but NOT "RAPID" (no false substring matches).
- Patterns are case-insensitive, so `"cuda"` matches "CUDA", "Cuda", and "cuda".
- Hyphens act as word boundaries in regex, so `"async"` matches "async-await" but this is usually desirable.

> [!CAUTION]
> Very short words (2-3 characters) are high risk for false positives. The word `"in"` as a pronunciation override would match inside many strings. Always test new entries with realistic sentences.

### Current Dictionary Structure (73 entries)

The dictionary is organized into semantic groups with comments:

```text
# Daemon / Daemonic (Unix terms)
# Proper Names
# Latin / Foreign Phrases  
# Japanese Names
# Technology Terms (async, CUDA, ONNX, PyTorch, etc.)
# Citrine-Specific (Citrine, Misaki, LiteLLM, etc.)
```

---

## Streaming TTS Integration ([streaming.py](src/agents/streaming.py))

### The TTS Buffer and Filtering

During streaming generation, `StreamHandler.stream_response()` maintains an instance of `TTSContentFilter` ([tts_filter.py](src/audio/tts_filter.py)) and an internal `tts_buffer: str = ""`. For every streaming chunk categorized as `agent`, the text is filtered and appended:

```python
tts_buffer += tts_filter.filter(text)
```

The buffer is flushed to the `on_tts_speak` callback under two conditions:

1. **Panel transitions / mode switches**: When `kind != current_kind` and the previous panel was `agent`, any buffered commentary is dispatched:

   ```python
   if current_kind == "agent" and tts_buffer.strip():
       if self.on_tts_speak:
           self.on_tts_speak(tts_buffer)
       tts_buffer = ""
   ```

2. **Stream completion**: When the async generator finishes, any remaining buffered text is flushed before finalizing the panel.

In `ReActAgent` ([agent_loop.py](src/agents/agent_loop.py)), `on_tts_speak` routes to `self._speak(text)`. This helper sanitizes the accumulated text via `sanitize_text(text)` and pushes it directly into `tts.speak_raw(clean_text)`.

### Code Block Handling ([tts_filter.py](src/audio/tts_filter.py))

Code syntax should never be read aloud verbatim. `TTSContentFilter` tracks fenced code block boundaries across streamed chunks by counting ` ``` ` markdown fences:

```python
fence_count = text.count("```")
if fence_count > 0:
    for _ in range(fence_count):
        if not self.in_code_block:
            out += " Code snippet provided. "
        self.in_code_block = not self.in_code_block

if not self.in_code_block and "```" not in text:
    out += text
```

- When an opening code fence appears (`not self.in_code_block`), the filter replaces it with `" Code snippet provided. "` and toggles `in_code_block = True`.
- While `in_code_block` is `True`, code body text is dropped from the TTS buffer.
- When the closing fence arrives, `in_code_block` flips back to `False`, allowing regular text that follows to resume voicing.
- The counting loop cleanly handles chunks containing multiple backtick fences (e.g., short inline code blocks within a single chunk).

---

## Lifecycle Integration ([main.py](main.py))

### Startup: ALSA Error Suppression ([boot.py](src/core/boot.py))

```python
import ctypes
ERROR_HANDLER_FUNC = ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_int, ...)
def py_error_handler(filename, line, function, _err, _fmt): pass
_c_error_handler = ERROR_HANDLER_FUNC(py_error_handler)
asound = ctypes.cdll.LoadLibrary("libasound.so.2")
asound.snd_lib_error_set_handler(_c_error_handler)
```

This runs inside `setup_environment()` in [`src/core/boot.py`](src/core/boot.py) at process startup, before Textual mounts and before any audio library is loaded. Without it, `sounddevice`/PortAudio emit chatty C-level diagnostics (e.g., `"ALSA lib pcm_dsnoop.c:... unable to open slave"`) directly to `stderr`, corrupting the TUI display.

The handler is a no-op function that silently intercepts all C-level ALSA diagnostics.

### Abort: `action_abort()`

```python
def action_abort(self) -> None:
    if self._active_worker and not self._active_worker.is_cancelled:
        self._active_worker.cancel()
        self._active_worker = None
        self._active_stream = None
        tts.interrupt()
        # ... update status, notify UI ...
```

When the user presses `Escape` or triggers abort, `action_abort()` immediately invokes `tts.interrupt()`. This drains both `text_queue` and `audio_queue` and calls `sounddevice.stop()` for instant hardware silence.

### Exit: Shutdown Hook

```python
try:
    tts.shutdown()
except Exception as e:
    logger.error(f"Failed to cleanly shutdown TTS: {e}")
```

Executed during Textual's teardown in `on_unmount()` and `action_quit()`. Sets the stop event, flushes pending queues, joins worker and player threads (2-second timeout), and stops audio output cleanly.

### Replay: `action_read_last()`

```python
def action_read_last(self) -> None:
    for event in reversed(self.session_log.events):
        if event.kind == "assistant":
            tts.speak(event.content or "")
            break
```

The user can press `r` in the TUI to re-read the last assistant response. This passes the assistant's message text to `tts.speak()`, which sanitizes and queues it for speech.

### Murmurs ([murmur_controller.py](src/ui/controllers/murmur_controller.py))

```python
config_tts = citrine_config.get("murmurs.tts", False)
if config_tts:
    tts.speak(clean_text)
```

Ambient murmurs displayed when the user is idle can optionally be spoken aloud. Managed by `MurmurController.check_ambient()`, this is gated by `murmurs.tts` in `.citrine/config.yaml` (default `false`).

---

## Configuration Reference

For the base `tts:` configuration keys and default values, please see the unified **[Configuration Guide](CONFIG.md)**.

### Voice Blending

Kokoro supports mixing multiple voices using weighted ratios in the `voice` field:

```yaml
voice: "af_heart(1)+af_nicole(5)"  # Nicole-dominant blend (1:5 ratio)
voice: "am_adam(3)+am_michael(1)"  # Adam-dominant blend (3:1 ratio)
```

The weights control relative influence on the synthesized speech characteristics (pitch, timbre, pacing). Higher weight = more of that voice's identity.

### `torch_threads` Tuning

This controls how many CPU threads PyTorch uses for inference in the TTS worker. The tradeoff:

| Value | Effect |
| :--- | :--- |
| Too high (≥ cores) | TTS inference is fast, but Textual's event loop is starved — input lag, frozen UI |
| Too low (1-2) | UI remains responsive, but speech generation stutters with audible gaps |
| Sweet spot (3-4) | Balance between generation speed and UI responsiveness |

**Guideline**: `min(4, physical_cores - 2)`. On a 4-core machine, use `2`. On 8+ cores, use `4`.

This setting has no effect when `device: "cuda"` — GPU inference doesn't use CPU threads.

### `split_pattern` Semantics

The `split_pattern` is passed to `KPipeline()` as the regex for splitting input text into smaller chunks for incremental synthesis. The default `\\n+` splits on newline boundaries, meaning each paragraph is synthesized as a separate audio segment.

In YAML, `\\n+` produces the Python string `\n+`, which `re` interprets as the regex "one or more newline characters".

> [!WARNING]
> Do not set `split_pattern` to match too aggressively (e.g., every word). Kokoro generates better prosody with multi-word input because it can plan intonation across phrase boundaries. Single-word chunks produce robotic, choppy speech.

---

## Design Decisions & Rationale

### Why a Singleton

The `tts = KokoroTTS()` singleton is instantiated at module level. This ensures:

- **One pipeline**: Kokoro's `KPipeline` loads a ~350MB model. Multiple instances would waste memory.
- **One audio output**: `sounddevice` serializes playback. Multiple player threads would interleave audio.
- **Shared interrupt state**: The Escape key needs a single target to silence all speech immediately.

The singleton is created on import of `tts_engine.py` but doesn't start threads or load models until the first `speak()` call (lazy initialization).

### Why Two Queues Instead of One

The system uses separate `text_queue` (text→worker) and `audio_queue` (worker→player) because:

- **Decoupled rates**: Text generation is fast (string operations). Audio synthesis is slow (model inference). Audio playback is real-time (24,000 samples/second). Each stage runs at its own pace.
- **Interrupt granularity**: `interrupt()` can drain both queues independently. Text that hasn't been synthesized yet is simply discarded (no wasted compute). Audio that's been synthesized but not played is also discarded (no wasted time).
- **Incremental streaming**: The worker yields audio chunks as they're generated and immediately queues them. The player can start playing chunk 1 while the worker generates chunk 2. Without two queues, everything would have to be generated before anything could play.

### Why `sanitize_text` Runs in `speak()`, Not in the Worker Thread

Normalization runs synchronously inside `speak()` (on the calling thread) rather than in the worker thread. This is intentional:

- **Predictable ordering**: If normalization ran in the worker, two rapid `speak()` calls could have their chunks interleaved after normalization.
- **Fail-fast**: If normalization crashes on unexpected input, the error surfaces at the call site (streaming handler or agent loop), not in a background thread where it would be silently logged.
- **Performance**: `sanitize_text()` is fast (~0.1ms per call, all precompiled regex). Moving it off-thread would add complexity for no meaningful benefit.

### Paragraph Splitting for TUI vs. Sentence Splitting for Web On-Demand

For live TUI playback, `tts.speak()` and `speak_raw()` split on paragraph boundaries (`\n\n+`) rather than individual sentence punctuation (`.`, `!`, `?`). This is because:

- LLMs frequently emit periods mid-sentence in streaming (e.g., `Dr. Smith`, `vs. the`, `e.g. this`).
- While abbreviation expansion in `sanitize_text()` handles common patterns, mid-stream sentence segmentation can still fragment words.
- Paragraph boundaries are structurally unambiguous — LLMs consistently use `\n\n` between complete ideas.
- Longer multi-sentence chunks produce noticeably superior prosody because Kokoro's neural model can plan pitch and intonation across natural phrase structures.

In contrast, Web UI on-demand streaming (`iter_synthesize_wav`) uses regex sentence splitting (`r"(?<=[.!?;:])\s+|\n+"`) specifically to minimize time-to-first-chunk (~350–400ms) over HTTP chunked streaming, prioritizing immediate playback latency for web clients.

### Why ALSA Suppression Uses ctypes Instead of `stderr` Redirect

Python-level `stderr` redirects (e.g., `contextlib.redirect_stderr`) don't catch C-level output. ALSA's error messages are emitted by `libasound.so` directly via C `fprintf(stderr, ...)`. The only way to intercept them is to install a custom error handler at the C level using `ctypes.cdll.LoadLibrary("libasound.so.2")`, implemented centrally in `src/core/boot.py` before any audio subsystem loads.

---

## Common Pitfalls

1. **Calling `tts.speak()` from `async` code without fire-and-forget**: `speak()` is synchronous but fast (just queue operations). It's safe to call directly from async handlers. Do not wrap it in `asyncio.to_thread()` — that adds unnecessary overhead for a non-blocking call.

2. **Duplicating normalization logic**: All TTS text must flow through `sanitize_text()` from `tts_parser.py`. Never add ad-hoc regex replacements at call sites. If a new normalization is needed, add it to the pipeline.

3. **Adding characters to `_UNSAFE_CHARS` that have spoken equivalents**: The symbols `%`, `°`, `&`, `+`, `^` all have natural spoken forms. They are handled by `_expand_symbols()` and `_expand_percentages()` before unsafe-char stripping runs. Adding them to the unsafe set would silently delete content instead of speaking it.

4. **Editing `pronunciations.yaml` without testing**: Always verify new entries with a full-pipeline test. Word-boundary regex can have surprising behavior with short words, hyphens, and acronyms.

5. **Setting `torch_threads` too high on low-core machines**: Causes the Textual event loop to starve, making the entire TUI unresponsive during speech generation. The default of `4` assumes a ≥6-core machine.

6. **Forgetting `tts.interrupt()` in new abort paths**: If you add any new "cancel current work" flow, it must call `tts.interrupt()` to prevent stale speech from continuing.

7. **Neglecting Web UI single-speaker coordination (`stopAllTTS`)**: Each `AgentMessage` in the web frontend renders an independent TTS button. Any new audio playback (or turn transition / abort / navigation) must call `stopAllTTS()` from `web/frontend/src/components/AgentMessage.tsx` to abort active fetches, stop playing Web Audio buffers, and reset prior message button states to avoid overlapping audio (double-speak).
