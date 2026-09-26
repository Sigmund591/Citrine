# Speech-to-Text (STT) Engine

How Citrine isolates local push-to-talk voice transcription without blocking the main process.

## Process Isolation

Audio capture and Whisper transcription run in a dedicated child daemon process. Running live microphone capture and heavy ML inference in the main Python runtime would trigger Global Interpreter Lock (GIL) contention, freezing the Textual TUI and dropping WebSocket frames.

```text
┌────────────────────────────────────────────────────────────────────────┐
│ UI Controller (src/ui/controllers/stt_controller.py)                   │
│ Single source of truth for `is_recording`. Manages mic button state.    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Method calls
┌───────────────────────────────────▼────────────────────────────────────┐
│ IPC Bridge (src/audio/stt_engine.py)                                   │
│ Manages process supervision and synchronized non-blocking pipe writes. │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ JSON over stdin/stdout pipes
┌───────────────────────────────────▼────────────────────────────────────┐
│ Child Daemon Process (src/audio/stt_server.py)                         │
│ Runs Whisper (`tiny.en` on CPU) and samples microphone input.          │
└────────────────────────────────────────────────────────────────────────┘
```

---

## Single Sources of Truth

- **Recording State:** `STTController.is_recording` is the sole authority for recording status. UI components query this controller to render recording badges and button pulse animations.
- **Dependency Detection:** `src/core/boot.is_stt_available()` checks for optional voice dependencies using `importlib.util.find_spec` rather than importing heavy modules at boot. If `RealtimeSTT` is absent, microphone buttons disable gracefully with zero import overhead.
- **IPC Protocol:** `src/audio/stt_engine.py` functions strictly as a pipe bridge. Ephemeral thread spawning has been eliminated in favor of synchronized, non-blocking pipe writes.

---

## IPC Protocol

The parent process and Whisper daemon communicate over standard I/O pipes using line-delimited commands and JSON payloads:

### Commands (`stdin`)

- `START\n`: Activates microphone input and begins buffering audio.
- `STOP\n`: Halts recording, runs Whisper inference on the buffered audio, and emits transcription text.
- `QUIT\n`: Initiates graceful daemon shutdown.

### Events (`stdout`)

- `{"type": "status", "status": "ready"}`: Whisper model loaded; microphone ready.
- `{"type": "status", "status": "listening"}`: Microphone actively capturing audio.
- `{"type": "transcription", "text": "..."}`: Transcribed text returned to the UI.
- `{"type": "error", "message": "..."}`: Runtime failure encountered.

---

## Operational Lifecycle

1. **Pre-Warming:** During application boot, `STTController` spawns the daemon in the background. By the time the user presses the microphone button, Whisper is already resident in memory.
2. **Push-to-Talk Execution:**
   - User clicks the mic button or triggers the shortcut.
   - `STTController` sets `is_recording = True` and dispatches `engine.start()`.
   - Clicking again toggles `engine.stop()`.
   - The daemon emits the transcribed text over stdout, which `STTController` injects directly into the prompt bar.
3. **Clean Teardown:** On application exit, the manager sends `QUIT` and allows 5 seconds for clean exit before issuing `SIGTERM`, preventing orphaned processes from locking microphone devices.

---

## Log Isolation

Because communication relies on stdout pipes, third-party libraries writing to stdout would corrupt JSON parsing. The daemon sets `REALTIME_STT_NO_LOGS="1"` and redirects internal logging to disk:

- `.citrine/logs/realtimesst.log`: Upstream library debug logs.
- `.citrine/logs/stt_server.log`: Daemon stderr and crash traces.
- `.citrine/logs/stt_init_error.txt`: Diagnostic artifact written if the daemon fails during initialization.
