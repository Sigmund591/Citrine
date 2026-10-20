---
name: tts-kokoro
description: "Use when optimizing Citrine's Kokoro TTS: text normalization, pronunciation overrides, phoneme tuning, voice configuration, inference performance, or debugging speech synthesis issues."
allowed-tools: read_file write_file run_bash_command
compatibility: ">=gpt-4o, >=claude-3-5-sonnet"
version: 1.0.0
author: Citrine Core
license: MIT
platforms: [linux]
metadata:
  author: "Citrine Core"
  version: "1.0.0"
  citrine:
    tags: [tts, kokoro, speech, phonetics, pronunciation, audio, voice, synthesis, g2p, misaki, ipa]
    related_skills: [code-intelligence]
---

# Kokoro TTS Engineering Skill

Expert-level playbook for Citrine's Kokoro text-to-speech subsystem. Covers phoneme strategy, text normalization, pronunciation overrides, voice configuration, inference optimization, and debugging.

## Architecture

```
speak() → text_queue → [Worker Thread: KPipeline] → audio_queue → [Player Thread: sounddevice]
```

### Critical Files

| File | Responsibility |
| :--- | :--- |
| `src/audio/tts_engine.py` | `KokoroTTS` singleton. Queue-based producer/consumer with `speak()`, `flush()`, `interrupt()`, `shutdown()`. |
| `src/audio/tts_parser.py` | 20-stage text normalization pipeline and pronunciation dictionary loader. |
| `src/agents/streaming.py` | Real-time TTS buffering during streaming agent output. |
| `src/agents/agent_loop.py` | Invokes `tts.speak()` on `final_answer` tool calls. |
| `.citrine/config.yaml` | `tts:` section: `enabled`, `voice`, `speed`, `device`, `lang_code`, `torch_threads`, `samplerate`, `split_pattern`. |
| `.citrine/pronunciations.yaml` | User pronunciation overrides. Supports respelling and Kokoro bracket IPA notation. |
| `main.py` | TTS lifecycle: ALSA error suppression, shutdown on exit, `tts.interrupt()` on Escape. |

### Threading Model

- **UI Thread** (Textual async loop): Calls `tts.speak()`, `tts.interrupt()`. Never blocks.
- **Worker Thread** (`TTS_Worker`): Dequeues text, runs `KPipeline`, enqueues audio chunks.
- **Player Thread** (`TTS_Player`): Dequeues audio, plays via `sounddevice.play()`, polls for interrupt.

> **Rule**: Never call blocking TTS operations from the UI thread. Always use `tts.speak()` which enqueues and returns immediately.

## When to Use This Skill

Use this skill when:

- A word is consistently mispronounced by Kokoro.
- Adding new pronunciation overrides to `pronunciations.yaml`.
- Tuning text normalization for a new domain (medical, legal, technical jargon).
- Optimizing TTS latency, memory, or CPU usage.
- Configuring voice parameters (speed, voice blending, device).
- Debugging silent/crashed TTS, audio glitches, or inference errors.
- Adding new text normalization rules (new abbreviations, units, formats).

Do not use this skill for:

- General codebase navigation (use `code-intelligence` instead).
- Web searches for documentation (use `web-research` instead).
- Modifying UI widgets unrelated to TTS.

## Text Normalization Pipeline

The `sanitize_text()` function in `tts_parser.py` applies 20 ordered stages. Text flows through every stage sequentially. The order matters.

### Stage Order (Critical)

```
1.  Strip XML/HTML tags
2.  Format markdown structure (adds terminal periods to headings and list items; replaces tables with "Table provided.")
3.  Expand dates
4.  Extract #hashtags, @usernames, URLs, emails (before markdown strips # and @)
5.  Strip markdown (code blocks → "Code snippet provided.", formatting → removed)
6.  Strip emojis
7.  Expand symbols (°→degrees, &→and, C++→C plus plus)
8.  Strip remaining Kokoro-unsafe characters (#, <, =, \, |, •, math symbols)
9.  Expand abbreviations (e.g.→for example, Dr.→Doctor)
10. Expand currencies ($10.50 → ten dollars and fifty cents)
11. Expand percentages (15% → fifteen percent)
12. Expand fractions (1/2 → one half)
13. Expand times (3:30 PM → three thirty P M)
14. Expand units (5kg → 5 kilograms, 100mph → 100 miles per hour)
15. Expand ordinals (1st → first, 21st → twenty first)
16. Expand numbers and years (1,234 → one thousand...; 2026 → twenty twenty six)
17. Replace Roman numerals in context (Chapter VII → Chapter seven)
18. Apply pronunciation dictionary (precompiled regex, case-insensitive)
19. Replace underscores with spaces
20. Normalize whitespace while preserving paragraph boundaries
```

### Adding New Normalization Rules

When adding a new category of text normalization:

1. Define the pattern as a **module-level precompiled regex** (never compile inside the pipeline function).
2. Write the expansion function as a standalone helper (e.g., `_expand_temperatures()`).
3. Insert the call at the correct position in `sanitize_text()` — order matters:
   - Semantic extraction (URLs, emails, hashtags) must happen BEFORE markdown stripping.
   - Symbol expansion must happen BEFORE unsafe char stripping.
   - Pronunciation dictionary must be the LAST content transformation (before whitespace normalization).
4. Add tests. Run: `python -c "from src.audio.tts_parser import sanitize_text; print(sanitize_text('YOUR TEST INPUT'))"`.

### Common Pitfalls

- **Stripping characters that have spoken equivalents**: Do NOT add `%`, `°`, `&`, `+` to the unsafe chars regex. They are handled by dedicated expansion functions.
- **Order-dependent bugs**: If hashtags lose their `#` before expansion, they won't be recognized. If emails lose their `@` to username expansion, they get mangled.
- **Overly aggressive regex**: `\b` treats hyphens as word boundaries. `re.IGNORECASE` on abbreviation patterns can cause false positives.

## Pronunciation Dictionary

### File: `.citrine/pronunciations.yaml`

```yaml
# Simple respelling (Kokoro says the replacement text):
"daemon": "daymon"

# Kokoro bracket IPA notation (model receives phoneme override directly):
"Kokoro": "[Kokoro/kˈOkəɹO/]"
```

### How It Works

1. On first `sanitize_text()` call, `get_pronunciations()` loads the YAML file and **precompiles** a regex pattern for every entry.
2. Patterns are cached in `_COMPILED_PATTERNS` and only rebuilt when the file's `mtime` changes.
3. Each entry creates a `re.compile(r"\b{word}\b", re.IGNORECASE)` pattern.
4. Replacements are applied in dictionary order during pipeline stage 17.

### Adding New Entries

When a word is mispronounced:

1. **Identify the problem**: Listen to the output. Is it a stress issue, vowel quality issue, or complete misread?
2. **Choose strategy**:
   - **Respelling** (easy): Write the word phonetically in English. Test by saying your respelling aloud — if it sounds right to you, Kokoro will likely handle it.
   - **IPA bracket notation** (precise): Use `[Word/IPA/]` syntax. This bypasses Misaki's G2P entirely and sends phonemes directly to the model.
3. **Test**: Run `python -c "from src.audio.tts_parser import sanitize_text; print(sanitize_text('sentence with THE WORD'))"` to verify the replacement.
4. **Check for false positives**: Ensure the word boundary regex doesn't match unintended substrings. Acronyms and very short words (2-3 chars) are high risk.

### Phonetic Analysis Framework

When deciding how to respell a word, think as a phonetician:

| Aspect | Consider |
| :--- | :--- |
| **Vowel quality** | Is the vowel long/short? Tense/lax? Kokoro's American English favors clear vowels. |
| **Stress** | Which syllable carries primary stress? Misaki sometimes guesses wrong on foreign words. |
| **Consonant clusters** | Does the word have unusual clusters (e.g., "strengths" /strɛŋkθs/)? |
| **Heteronyms** | Same spelling, different pronunciation by context (read/read, live/live). Cannot be fixed with simple dictionary — requires contextual NLP. |
| **Foreign origin** | French, German, Japanese words often need explicit overrides because espeak-ng's fallback uses English phonology. |

### Known Kokoro/Misaki Limitations

- **espeak-ng fallback**: Words not in Misaki's lexicon fall back to espeak-ng, which uses rule-based G2P. Quality varies by language of origin.
- **Compound words**: Misaki may split or fail to split compounds incorrectly. Add explicit entries.
- **Acronyms**: Misaki already spells out standard acronyms (API, CLI, HTTP, HTTPS, SSH, SSL, TLS, DNS, TCP, UDP, MCP) with natural letter stress. Never add letter-spaced overrides like `"API": "A P I"`; Misaki treats standalone `"A"` as the indefinite article `/ɐ/` (*"uh"*), producing *"uh-pee-eye"*. For acronyms that Misaki incorrectly reads as words (like `TUI` → *"too-ee"*), use hyphenated letters (`"T-U-I"`).
- **Numbers in words**: "GPT4" may not split correctly. Pre-normalize to "GPT 4" in the parser.

## Voice Configuration

### Config: `.citrine/config.yaml` → `tts:` section

```yaml
tts:
  enabled: true          # Master switch. false = no TTS output.
  voice: "af_heart"      # Voice identifier. See available voices below.
  speed: 1.2             # Speech rate multiplier. 1.0 = default, 1.2 = slightly faster.
  device: "cpu"          # "cpu" or "cuda" (requires NVIDIA GPU + CUDA toolkit).
  lang_code: "a"         # "a"=American English, "b"=British, "e"=Spanish, "f"=French, etc.
  torch_threads: 4       # CPU threads for TTS inference. Balance with UI responsiveness.
  samplerate: 24000      # Must match Kokoro's output (24kHz). Do not change.
  split_pattern: "\\n+"  # Regex for KPipeline text chunking.
```

### Available Voices

| Voice ID | Description |
| :--- | :--- |
| `af_heart` | Default female, warm and natural |
| `af_bella` | Female, clear and articulate |
| `af_sarah` | Female, soft and expressive |
| `af_nicole` | Female, professional tone |
| `am_adam` | Male, warm baritone |
| `am_michael` | Male, clear tenor |
| `bf_emma` | British female |
| `bm_george` | British male |

### Voice Blending

Kokoro supports mixing voices with weighted ratios:

```yaml
voice: "af_heart(1)+af_nicole(5)"  # 1:5 blend, Nicole-dominant
```

The weight ratio controls influence. Higher weight = more of that voice's characteristics.

### Speed Tuning

| Speed | Use Case |
| :--- | :--- |
| 0.8 | Dictation, careful listening |
| 1.0 | Default, conversational |
| 1.2 | Agent responses (Citrine default) — slightly faster than natural |
| 1.5 | Skimming, notifications |
| 2.0+ | Speed listening (quality degrades) |

## Performance Optimization

### CPU Mode (default)

```yaml
device: "cpu"
torch_threads: 4  # Tune this based on your CPU core count
```

- `torch_threads` controls `torch.set_num_threads()` inside the TTS worker.
- Too high: Starves the Textual UI event loop, causing input lag.
- Too low: Causes stuttering/gaps in speech.
- **Guideline**: Set to `min(4, physical_cores - 2)`.

### GPU Mode

```yaml
device: "cuda"  # Requires: pip install torch with CUDA support
```

- Moves inference to GPU. Dramatically reduces generation latency.
- VRAM requirement: ~500MB for Kokoro-82M.
- GPU mode makes `torch_threads` irrelevant (inference is on GPU).
- Recommended if you have any NVIDIA GPU with ≥1GB VRAM.

### Latency Reduction

1. **Incremental streaming**: Audio chunks play as they're generated (already implemented). Each sentence-level chunk plays independently.
2. **Split pattern tuning**: The default `\\n+` splits on paragraph boundaries. For faster first-audio, consider `\\. |\\n+` to split on sentences.
3. **Background initialization**: The KPipeline loads lazily on first `speak()`. To eliminate cold-start delay, trigger a silent speak early in the app lifecycle.

### Memory Considerations

- Kokoro-82M model: ~350MB RAM (CPU) or ~500MB VRAM (GPU).
- `torch.set_num_threads(4)` reduces peak memory from thread-local allocations.
- The pipeline is initialized once and reused — no per-utterance allocation overhead.

## Debugging

### Problem: No Audio Output

1. Check `tts.enabled` in config.yaml → must be `true`.
2. Check that `sounddevice` can find an audio device: `python -c "import sounddevice; print(sounddevice.query_devices())"`.
3. Check ALSA errors in terminal output (suppressed by default in `main.py` via ctypes).
4. Check the TTS worker thread is alive: Look for `"Kokoro pipeline initialized"` in log output.

### Problem: Word Mispronounced

1. Test in isolation: `python -c "from src.audio.tts_parser import sanitize_text; print(sanitize_text('the problematic word'))"`.
2. If the sanitized output looks correct but speech is wrong → add a pronunciation override to `pronunciations.yaml`.
3. If the sanitized output is mangled → the normalization pipeline has a bug. Check stage ordering.

### Problem: TTS Keeps Speaking After Abort

1. Verify `tts.interrupt()` is called in `action_abort()` in `main.py`.
2. Check that `_interrupt_event` is being checked in both `_process_queue()` and `_playback_worker()`.
3. The playback loop polls every 50ms — there may be up to 50ms of residual audio.

### Problem: Slow First Utterance

1. KPipeline loads lazily on first speak(). The model download/load takes 2-5 seconds.
2. To warm up: Call `tts.speak(".")` during app startup (the period produces minimal audio).
3. Check `torch_threads` — too few threads causes slow generation.

### Problem: Kokoro Crashes on Specific Text

1. Likely cause: Unsafe characters reaching Misaki's phonemizer.
2. Check that `sanitize_text()` strips the problematic characters.
3. Known crash triggers: `[`, `]`, `#`, `<`, `>`, `=`, `\`, `^`, `|`, `•` and certain Unicode symbols.
4. Add the character to `_UNSAFE_CHARS` regex in `tts_parser.py`.

## Verification Checklist

- [ ] Text normalization produces clean, natural English for all input types.
- [ ] Pronunciation overrides load correctly (check `_COMPILED_PATTERNS` count).
- [ ] No characters in the Kokoro-unsafe set reach the pipeline.
- [ ] `tts.interrupt()` stops playback within ~50ms.
- [ ] Voice configuration loads from config.yaml correctly.
- [ ] Audio chunks stream incrementally (not concatenated before playback).
- [ ] CPU thread count balanced with UI responsiveness.
- [ ] All changes tested: `python -c "from src.audio.tts_parser import sanitize_text; print(sanitize_text('test text'))"`.

## Tool Documentation

To use the tools below, you MUST call the `call_tool` base tool, passing the name of the tool and the expected arguments.

**`run_bash_command`**

- Description: Run TTS tests or benchmark audio synthesis commands.
- Arguments: `{"command": "string"}`
- Usage: `call_tool(name="run_bash_command", arguments={"command": "pytest tests/audio/"})`
