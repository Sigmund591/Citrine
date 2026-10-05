# TTS Conventions

How Citrine converts text to speech using [Kokoro TTS](https://github.com/hexgrad/kokoro).

## Architecture

The text-to-speech system runs across three separate threads: the main UI thread queues text, a worker thread runs neural inference, and a dedicated playback thread drives audio hardware via `sounddevice`. This guarantees that audio generation never freezes the terminal UI or drops WebSocket frames.

```text
src/audio/
├── tts_engine.py    ← KokoroTTS singleton, LRU synthesis cache, prewarming, and worker manager
├── tts_parser.py    ← 19-stage deterministic text normalization pipeline
└── tts_filter.py    ← Code-block filter preventing raw markdown from being spoken

src/web/
└── audio_service.py ← Server-side TTS endpoint and NDJSON streaming adapter
```

### Data Pipeline

1. **Submission:** UI events, streaming handlers, or final turn handlers call `tts.speak(text)`. Text is normalized and queued immediately without blocking the caller.
2. **Inference Worker:** Consumes text from the queue, executes Kokoro synthesis on CPU or CUDA, and places generated audio chunks into the playback queue.
3. **Playback Worker:** Pulls raw audio buffers from the playback queue and streams them to the system audio device.

---

## The TTS Singleton (`tts_engine.py`)

A single `KokoroTTS` instance is initialized at module scope (`tts = KokoroTTS()`).

### Core Methods & Caching

| Method / Symbol | Behavior |
| --- | --- |
| `speak(text)` | Normalizes text, splits into paragraphs, and queues for playback. |
| `speak_raw(text)` | Queues text directly without running regex normalization (used when text is pre-sanitized). |
| `flush()` | Clears pending text and audio queues while preserving active worker threads. |
| `interrupt()` | Immediately halts active audio playback and discards pending work (bound to the `Escape` key). |
| `shutdown()` | Gracefully joins worker threads during application shutdown. |
| `synthesize_wav(text)` | Generates complete WAV bytes in memory. |
| `iter_synthesize_wav(text)` | Yields sentence-by-sentence WAV frames (used by the Web API). |
| `prewarm_tts()` | Eagerly initializes Kokoro pipeline on a background thread to eliminate first-request cold starts. |
| `_TTS_CACHE` | Thread-safe 32-entry LRU cache keyed by SHA-256 hash of input text (`_tts_cache_get`, `_tts_cache_put`). |

### Lazy Model Loading

Imports for heavy numerical and audio libraries (`torch`, `sounddevice`, `kokoro`) are deferred until the inference worker initializes. This keeps CLI startup fast, avoids loading ML runtimes when TTS is disabled, and prevents ALSA driver initialization warnings from corrupting the terminal screen during boot.

---

## The Text Normalization Pipeline (`tts_parser.py`)

Raw LLM output contains markdown formatting, emojis, mathematical notations, and code blocks that degrade speech synthesis. Text passes through a deterministic 19-stage normalization pipeline before hitting Kokoro:

```text
 Stage │ Transformation                          │ Rationale
───────┼────────────────────────────────────────┼────────────────────────────────────────
   1   │ Strip XML/HTML tags                    │ Eliminates <system_notice>, <tool_result>, etc.
   2   │ Expand dates                           │ Runs before symbol handling so hyphens and slashes in dates survive
   3   │ Expand URLs, emails, hashtags, @users  │ Runs before markdown stripping removes the symbols (#, @)
   4   │ Strip markdown formatting              │ Keeps link text and inline code; replaces code blocks with a spoken stub
   5   │ Strip emojis                           │ Removes Unicode emojis that crash tokenizers
   6   │ Expand symbols                         │ ° → degrees, & → and, C++ → C plus plus
   7   │ Strip unsafe characters                │ Runs after symbol expansion so ° and & are retained
   8   │ Expand abbreviations                   │ e.g. → for example, Dr. → Doctor
   9   │ Expand currency                        │ $10.50 → ten dollars and fifty cents
  10   │ Expand percentages                     │ 15% → fifteen percent
  11   │ Expand fractions                       │ 1/2 → one half
  12   │ Expand times                           │ 3:30 PM → three thirty P M
  13   │ Expand units                           │ 5kg → 5 kilograms
  14   │ Expand ordinals                        │ 1st → first
  15   │ Expand numbers and years               │ 1,234,567 → one million two hundred thirty-four thousand...; 2026 → twenty twenty-six
  16   │ Convert Roman numerals                 │ Chapter VII → Chapter seven
  17   │ Apply pronunciation dictionary         │ daemon → daymon (must run after all content expansions)
  18   │ Replace underscores                    │ file_name → file name
  19   │ Normalize whitespace                   │ Collapses extra whitespace and converts single newlines
```

### Ordering Rules

- **Hashtags before Markdown:** Markdown stripping converts `#Tag` to `Tag` before the hashtag expander can parse it. Extract special symbols first.
- **Symbols before Unsafe Stripping:** Expanding `&` to `and` must precede the unsafe character filter, or ampersands are deleted silently.
- **Pronunciations Last:** Pronunciation replacements rely on word boundaries (`\b`) and must run on final, normalized tokens.

---

## TTS Providers & API Services

Citrine supports both local neural synthesis and cloud/custom TTS API services through LiteLLM. Configure your choice under `tts:` in `.citrine/config.yaml`:

| Provider | `tts.provider` | Default Voice | Requirements |
| --- | --- | --- | --- |
| **Kokoro (Local)** | `"kokoro"` | `"af_heart"` | `citrine[voice]` (`torch`, `kokoro`, `sounddevice`) |
| **OpenRouter** | `"openrouter"` | `"alloy"` | `OPENROUTER_API_KEY` in `.env` |
| **OpenAI** | `"openai"` | `"alloy"` | `OPENAI_API_KEY` in `.env` |
| **ElevenLabs** | `"elevenlabs"` | Voice ID | `ELEVENLABS_API_KEY` in `.env` |
| **OpenAI-Compatible** | `"openai"` | Custom | `tts.api_base` pointing to local server (Speaches, LocalAI) |

### API Configuration Examples

#### OpenRouter Audio / Speech

```yaml
tts:
  enabled: true
  provider: "openrouter"
  model: "openai/tts-1"   # or "openai/tts-1-hd"
  voice: "nova"           # alloy, echo, fable, onyx, nova, shimmer
```

#### OpenAI Audio / Speech

```yaml
tts:
  enabled: true
  provider: "openai"
  model: "tts-1"       # or "tts-1-hd"
  voice: "nova"        # alloy, echo, fable, onyx, nova, shimmer
```

#### ElevenLabs

```yaml
tts:
  enabled: true
  provider: "elevenlabs"
  model: "eleven_multilingual_v2"
  voice: "21m00Tcm4TlvDq8ikWAM"
```

#### Local OpenAI-Compatible Server (Speaches, openedai-speech)

```yaml
tts:
  enabled: true
  provider: "openai"
  model: "tts-1"
  api_base: "http://127.0.0.1:8000/v1"
  voice: "alloy"
```

Regardless of provider, all synthesis requests pass through the exact same 19-stage normalization pipeline ([tts_parser.py](../../src/audio/tts_parser.py)) and code-fence filter ([tts_filter.py](../../src/audio/tts_filter.py)) to prevent wasting API credits or speaking raw markdown blocks.

---

## Voice Profiles & Blending (Kokoro)

When using the `"kokoro"` provider, Citrine supports discrete voice targets and weighted voice blending via `tts.voice` in `.citrine/config.yaml`:

- **Single Voice:** `"af_heart"`, `"af_bella"`, `"af_sarah"`, `"am_adam"`, `"am_michael"`.
- **Weighted Blending:** Combine multiple voice embeddings with scalar weights:

  ```yaml
  tts:
    voice: "af_heart(1)+af_nicole(5)"
  ```

  During initialization, Kokoro loads the specified voice vectors, applies linear weighting, and normalizes the resulting embedding for synthesis.

---

## Pronunciation Dictionary (`pronunciations.yaml`)

Custom phonetic corrections are defined in `.citrine/pronunciations.yaml`. The dictionary supports standard word replacements or Kokoro phoneme bracket notation:

```yaml
"daemon": "daymon"
"PyTorch": "pie torch"
"CUDA": "koodah"
"Kokoro": "[Kokoro/kˈOkəɹO/]"
```

- **Word Boundary Matching:** Matches enforce strict regex word boundaries (`\b`), preventing short acronyms like `"API"` from corrupting substrings inside words like `"rapid"`.
- **Live Hot-Reloading:** `src/audio/tts_parser.py` monitors the file modification time (`os.path.getmtime`). When `pronunciations.yaml` is edited and saved on disk, the parser automatically clears `_PRONUNCIATION_CACHE`, recompiles all regex patterns, and applies the new pronunciations on the next turn without restarting the application.

---

## Code Block Filtering (`tts_filter.py`)

`TTSContentFilter` intercepts real-time token streams. When an opening markdown code fence (` ``` `) is detected, code content is discarded and replaced with `" Code snippet provided. "`. Natural speech resumes upon receiving the closing fence.
