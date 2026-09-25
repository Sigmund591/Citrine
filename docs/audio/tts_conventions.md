# TTS Conventions

How Citrine converts text to speech using [Kokoro TTS](https://github.com/hexgrad/kokoro).

The system runs on three threads: the Textual UI thread queues up the text, a worker thread runs the inference model, and a player thread outputs the audio. This ensures the UI never freezes while waiting for speech generation. All TTS operations return immediately.

## Architecture

```text
src/audio/
├── tts_engine.py    ← The main KokoroTTS singleton and thread manager
├── tts_parser.py    ← 19-stage text cleanup pipeline
├── tts_filter.py    ← Filters out markdown code blocks during streaming
├── stt_engine.py    ← Speech-to-text manager
└── stt_server.py    ← Isolated Whisper daemon

src/agents/
├── streaming.py     ← Buffers real-time TTS chunks
└── agent_loop.py    ← Routes final answers to the TTS engine

main.py              ← Handles startup, shutdown, and interrupts (Escape key)

.citrine/
├── config.yaml      ← TTS settings (voice, speed, device)
└── pronunciations.yaml ← Custom word pronunciations
```

### How Data Flows

1. **Callers:** The UI, the streaming handler, or the agent loop calls `tts.speak(text)`. This queues the text and returns instantly.
2. **Worker Thread:** Picks up the text, runs it through the Kokoro model, and queues the resulting audio chunks.
3. **Player Thread:** Picks up the audio chunks and plays them through `sounddevice`.

### When TTS Happens

- **Streaming:** As the agent types its response, the text is buffered and spoken in chunks.
- **Final Answers:** When a tool finishes and returns a `final_answer`, that payload is spoken.
- **Murmurs:** If enabled in config, the agent will speak its idle murmurs.
- **Web UI:** Clicking "Read" on a message streams the audio to the browser. (The web server disables local hardware playback to avoid double-speaking).

## The TTS Singleton (`tts_engine.py`)

We initialize `KokoroTTS` once at the module level (`tts = KokoroTTS()`).

### Public API

| Method | What it does |
| :--- | :--- |
| `speak(text)` | Cleans up the text, splits it by paragraphs, and queues it. |
| `speak_raw(text)` | Queues text directly without cleaning it (used when already cleaned). |
| `flush()` | Empties the queues but keeps threads alive. |
| `interrupt()` | Instantly stops playback and clears all pending work (used for Escape key). |
| `shutdown()` | Stops everything and safely closes threads on app exit. |
| `synthesize_wav(text)` | Generates a full WAV file in memory. |
| `iter_synthesize_wav(text)` | Streams sentence-by-sentence audio (used by the Web UI). |

### Lazy Loading

We intentionally delay importing heavy libraries like `torch` and `sounddevice` until the worker thread actually needs them. This keeps the app startup lightning fast, saves memory if TTS is disabled, and prevents ALSA audio errors from corrupting the terminal UI during boot.

## The Cleanup Pipeline (`tts_parser.py`)

LLMs spit out markdown, emojis, and symbols that crash Kokoro or sound terrible (like "asterisk asterisk bold"). We run all text through a strict 19-stage cleanup pipeline before Kokoro sees it.

Order matters here. If you change the sequence, things break silently.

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

### Critical Rules

- **URLs before Markdown:** If you strip markdown `#` before extracting hashtags, `#KokoroTTS` becomes `KokoroTTS` instead of `Kokoro TTS`.
- **Symbols before Unsafe Chars:** We have to convert `&` to `and` before the unsafe char stripper blindly deletes it.
- **Dictionary Last:** The pronunciation dictionary relies on word boundaries. It needs the final, cleaned-up text to work correctly.

All regex patterns are compiled once when the module loads, except for the pronunciation dictionary, which reloads automatically if you edit its YAML file.

## Pronunciation Dictionary

You can fix how Kokoro says specific words by editing `.citrine/pronunciations.yaml`.

You can use simple respellings:

```yaml
"daemon": "daymon"
"PyTorch": "pie torch"
"CUDA": "koodah"
```

Or you can use Kokoro's bracket notation for exact phonemes:

```yaml
"Kokoro": "[Kokoro/kˈOkəɹO/]"
```

Because the dictionary uses exact word boundaries (`\b`), `"API"` will match "the API works" but it won't accidentally match "RAPID".

## Handling Code Blocks

We obviously don't want the agent reading code aloud verbatim. `TTSContentFilter` watches the incoming stream for triple backticks. When it sees an opening fence, it drops the code and inserts `" Code snippet provided. "`. It resumes normal speech once it hits the closing fence.

## Why We Built It This Way

- **Why a Singleton?** The Kokoro model is huge (~350MB). Loading it multiple times would waste memory. We also need a single point of control so the Escape key can instantly silence all audio.
- **Why Two Queues?** Text cleanup is instant, model inference is slow, and audio playback is real-time. Separate queues let each stage run at its own pace without blocking the others.
- **Why Cleanup on the Main Thread?** We run `sanitize_text()` synchronously before queuing. It's extremely fast (~0.1ms), and doing it upfront guarantees chunks stay in the right order and any regex crashes fail loudly instead of dying silently in a background thread.
- **Paragraphs vs Sentences:** In the terminal, we split text by paragraphs (`\n\n`) because Kokoro produces much better natural intonation when it has more context. But in the Web UI, we split by sentences to minimize the delay before the first audio chunk starts playing.

## Common Pitfalls

- **Don't duplicate cleanup logic:** All TTS text goes through `sanitize_text()`. Never write custom regex replacements at the call site.
- **Watch out for short dictionary words:** Overriding a two-letter word in `pronunciations.yaml` is risky and can cause false positive matches.
- **Web UI double-speak:** If you build a new audio feature in the web frontend, make sure to call `stopAllTTS()` first so you don't overlap with existing playback.
