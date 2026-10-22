# TTS Conventions

How Citrine converts text to speech using Kokoro TTS and external speech APIs.

## Architecture

The text-to-speech system runs across three separate threads. The caller queues text, a worker thread runs neural inference, and a player thread streams audio to hardware through `sounddevice`. Audio generation never freezes the terminal UI or drops WebSocket frames.

```text
src/audio/
├── tts_engine.py    # KokoroTTS singleton, LRU cache, thread workers, and streaming chunker
├── tts_parser.py    # 20-stage text normalization and structural cadence pipeline
└── tts_filter.py    # Code-block filter replacing syntax fences with spoken stubs

src/web/
└── audio_service.py # Server-side TTS endpoint and NDJSON streaming adapter
```

### Data Pipeline

1. **Submission:** UI events, streaming handlers, or final turn handlers call `tts.speak(text)`. The parser normalizes text, splits it into paragraph chunks, and queues them immediately.
2. **Inference Worker (`TTS_Worker`):** Dequeues text chunks, splits them into sentence segments via `split_pattern`, executes Kokoro synthesis on CPU or CUDA, and pushes audio buffers to the playback queue.
3. **Playback Worker (`TTS_Player`):** Dequeues raw audio buffers and streams them to the system audio device via `sounddevice`.

For web clients, `tts.iter_synthesize_wav(text)` yields sentence-by-sentence WAV frames directly to an NDJSON or WebSocket stream without touching system audio drivers.

---

## The TTS Engine (`src/audio/tts_engine.py`)

A single `KokoroTTS` instance lives at module scope (`tts = KokoroTTS()`).

### Core Methods and Cache

| Method or Symbol | Purpose |
| :--- | :--- |
| `speak(text)` | Normalizes text, splits on double newlines, and queues paragraphs for playback. |
| `speak_raw(text)` | Queues text directly without running `sanitize_text()`. Used when text is already clean. |
| `flush()` | Empties pending text and audio queues without stopping background worker threads. |
| `interrupt()` | Stops playback immediately and clears pending audio. Bound to `Escape` in the TUI. |
| `shutdown()` | Joins worker threads cleanly during process exit. |
| `synthesize_wav(text)` | Synthesizes speech for complete text and returns WAV bytes in memory. |
| `iter_synthesize_wav(text)` | Yields `TTSChunkResult` objects per sentence for HTTP and WebSocket streams. |
| `prewarm_tts()` | Runs a micro-inference on a background thread during boot to eliminate first-request delay. |
| `_TTS_CACHE` | Thread-safe 32-entry LRU cache keyed by SHA-256 hash of normalized text. |

### Lazy Initialization

Heavy dependencies (`torch`, `kokoro`, `sounddevice`) load only when the engine initializes its pipeline. This keeps CLI startup fast, avoids loading ML runtimes when TTS is disabled, and prevents ALSA driver initialization warnings from corrupting terminal output during boot.

---

## The Normalization Pipeline (`src/audio/tts_parser.py`)

LLM responses contain markdown formatting, code blocks, tables, and developer jargon. Feeding raw markdown to Kokoro causes breathless run-on sentences, missing pauses, and mispronounced syntax.

Text runs through a deterministic 24-stage pipeline in [`sanitize_text()`](file:///mnt/970_Evo/Projects/Citrine/src/audio/tts_parser.py):

```text
 Stage │ Transformation                          │ Purpose
───────┼────────────────────────────────────────┼────────────────────────────────────────
   1   │ Strip fenced code blocks               │ Replaces blocks with "Code snippet provided." before parsing structure.
   2   │ Protect inline code tokens             │ Shields inline expressions (e.g. `List<String>`) from XML/markup cleanup.
   3   │ Strip XML/HTML tags                    │ Drops internal agent tags (<system_notice>, <tool_result>).
   4   │ Format markdown structure (cadence)    │ Adds periods to headings and lists; replaces tables with "Table provided."
   5   │ Expand dates                           │ Expands ISO and US dates before symbol filters touch hyphens or slashes.
   6   │ Extract semantic tokens                │ Expands URLs, emails, #hashtags, and @mentions before markdown stripping.
   7   │ Strip markdown formatting & links      │ Strips bold/italics syntax while retaining markdown link display text.
   8   │ Restore protected inline code          │ Reinserts cleaned inline code tokens for downstream expansions.
  8.5  │ Apply pronunciation dictionary         │ Applies overrides early, protecting with null-byte tokens (\x00PRON_N\x00).
   9   │ Strip emojis                           │ Drops Unicode emojis that crash tokenizers.
  10   │ Expand filenames and extensions        │ Converts file extensions (.py, .ts, etc.) to natural spoken words ("dot P Y").
  11   │ Expand symbols                         │ Converts °, &, C++, C# to spoken equivalents before unsafe character filter.
  12   │ Strip unsafe characters                │ Drops math operators and structural delimiters (#, |, =, •).
  13   │ Expand abbreviations                   │ Expands e.g., i.e., Dr., vs., w/, w/o to full words.
  14   │ Expand currency                        │ Converts $10.50 to ten dollars and fifty cents.
  15   │ Expand percentages                     │ Converts 15% to fifteen percent.
  16   │ Expand fractions                       │ Converts 1/2 to one half, 3/4 to three quarters.
  17   │ Expand times                           │ Converts 3:30 PM to three thirty P M.
  18   │ Expand units                           │ Converts 5kg to 5 kilograms, 2.5GB to 2.5 gigabytes (bounded lookbehind).
  19   │ Expand ordinals                        │ Converts 1st to first, 22nd to twenty second, 100th to one hundredth.
  20   │ Expand numbers and years               │ Converts 1,234 and negative numbers (-5) to words; leaves calendar years.
  21   │ Convert Roman numerals                 │ Replaces numerals with words when preceded by context (Chapter IV → Chapter four).
  22   │ (Early protection at 8.5)              │ Overrides shielded from downstream number, unit, and filename filters.
  23   │ Replace underscores                    │ Converts snake_case identifiers to space-separated words.
 23.5  │ Restore pronunciation overrides        │ Reinserts protected pronunciation tokens before whitespace normalization.
  24   │ Normalize whitespace                   │ Collapses soft wraps to spaces while keeping paragraph boundaries intact.
```

### Essay Structure and Cadence

Reading long technical essays aloud requires proper punctuation. Kokoro uses punctuation to trigger pitch drops and breathing pauses:

1. **Headings:** Headings like `### Architecture Overview` gain a trailing period and are wrapped in double newlines (`\n\n`). Kokoro drops pitch at the period and takes a natural breath before reading the next paragraph.
2. **Lists:** Bullet markers (`- `, `* `, `+ `) and numbers (`1. `) are stripped. Each item gains a terminal period and is placed on its own paragraph boundary. Items sound like deliberate statements rather than an uninterrupted stream of words.
3. **Tables:** Markdown tables convert to `"Table provided."` instead of reading ASCII pipe characters and dashes aloud.

---

## Sentence Chunking and Prosody (`split_pattern`)

Kokoro's StyleTTS2 acoustic model has a maximum context window of 510 tokens. Feeding an entire multi-paragraph essay into a single forward pass causes style drift, where pitch, pace, and vocal tone wander mid-paragraph.

Citrine configures `split_pattern` to break text on sentence terminators:

```yaml
tts:
  split_pattern: "(?<=[.!?;:])\\s+|\\n+"
```

- Each chunk passed to Kokoro contains 1 to 2 complete sentences (15 to 35 words).
- Chunks stay well below the 510-token limit, keeping voice timbre stable.
- The player thread consumes audio buffers from `audio_queue` gaplessly while the inference worker prepares upcoming sentences in the background.

---

## Pronunciation Overrides (`.citrine/pronunciations.yaml`)

Kokoro uses the **Misaki** G2P frontend. Misaki already knows how to pronounce standard English words, common abbreviations, and technical acronyms (`API`, `CLI`, `HTTP`, `HTTPS`, `SSH`, `SSL`, `TLS`, `DNS`, `TCP`, `UDP`).

Do not add phonetic respellings for words Misaki already handles. For example, replacing `API` with `A P I` causes Misaki to read `A` as the indefinite article `/ɐ/`, producing *"uh-pee-eye"*.

### What Belongs in `pronunciations.yaml`

Use overrides strictly for:

1. **Terms Misaki spells out as letters instead of words:**
   - `JSON`: `"jay son"` (Misaki defaults to J-S-O-N)
   - `CUDA`: `"koodah"` (Misaki defaults to C-U-D-A)
   - `YAML`: `"yammel"` (Misaki defaults to Y-A-M-L)
   - `TOML`: `"tommel"` (Misaki defaults to T-O-M-L)
   - `daemon`: `"daymon"` (Misaki defaults to demon)
   - `SQLite`: `"sequel lite"` (Misaki defaults to S-Q-Lite)
2. **Proper names and foreign phrases:**
   - `amor fati`: `"amor fah-tee"`
   - `Kokoro`: `"ko-ko-roh"`
   - `Misaki`: `"Mee-sah-kee"`
3. **Exact bracket IPA notation:**
   Kokoro supports passing phonemes directly to bypass G2P:
   ```yaml
   "Kokoro": "[Kokoro/kˈOkəɹO/]"
   ```

### Hot Reloading

[`src/audio/tts_parser.py`](file:///mnt/970_Evo/Projects/Citrine/src/audio/tts_parser.py#L25) checks the modification time (`mtime`) of `.citrine/pronunciations.yaml`. Edits to the file take effect on the next turn without restarting Citrine.

---

## TTS Providers

Citrine supports local Kokoro synthesis and cloud API providers through LiteLLM. Configure your choice under `tts:` in `.citrine/config.yaml`:

| Provider | `tts.provider` | Default Voice | Requirements |
| :--- | :--- | :--- | :--- |
| **Kokoro (Local)** | `"kokoro"` | `"af_heart"` | `citrine[voice]` (`torch`, `kokoro`, `sounddevice`) |
| **OpenRouter** | `"openrouter"` | `"alloy"` | `OPENROUTER_API_KEY` in `.env` |
| **OpenAI** | `"openai"` | `"alloy"` | `OPENAI_API_KEY` in `.env` |
| **ElevenLabs** | `"elevenlabs"` | Voice ID | `ELEVENLABS_API_KEY` in `.env` |
| **OpenAI-Compatible** | `"openai"` | Custom | `tts.api_base` pointing to local server (Speaches, LocalAI) |

All providers share the exact same 20-stage normalization pipeline and code filter before synthesis.

### Voice Blending (Kokoro)

When using the `"kokoro"` provider, Citrine supports single voices and weighted combinations in `config.yaml`:

- **Single Voice:** `"af_heart"`, `"af_bella"`, `"af_sarah"`, `"am_adam"`, `"am_michael"`.
- **Weighted Blending:** Combine embeddings using weights:
  ```yaml
  tts:
    voice: "af_heart(1)+af_nicole(5)"
  ```
  The engine loads both voice tensors, computes the weighted sum, and normalizes the vector on device.
