# Speech-to-Text (STT) Engine

Local push-to-talk voice transcription in Citrine runs outside the main Python process.

## Process Isolation

Live microphone sampling and Whisper inference run in a dedicated daemon (`src/audio/stt_server.py`). Running PyTorch or audio capture in the main process locks the GIL, stutters Textual frame rendering, and drops WebSocket connections.

```text
┌────────────────────────────────────────────────────────────────────────┐
│ UI Controller (src/tui/controllers/stt_controller.py)                  │
│ Single source of truth for `is_recording`. Drives mic button state.    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Method calls
┌───────────────────────────────────▼────────────────────────────────────┐
│ IPC Bridge (src/audio/stt_engine.py)                                   │
│ Supervises daemon lifecycle and non-blocking pipe writes.              │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ JSON over stdin/stdout pipes
┌───────────────────────────────────▼────────────────────────────────────┐
│ Child Daemon Process (src/audio/stt_server.py)                         │
│ Runs Whisper (`tiny.en` on CPU) and samples microphone input.          │
└────────────────────────────────────────────────────────────────────────┘
```

---

## Single Sources of Truth

- **Recording State:** `STTController.is_recording` owns recording state. TUI widgets read this flag to render badges and trigger button pulse animations.
- **Dependency Detection:** `src/core/boot.is_stt_available()` uses `importlib.util.find_spec` to detect voice libraries. If `RealtimeSTT` is missing, the mic button disables immediately with zero import overhead.
- **IPC Protocol:** `src/audio/stt_engine.py` is strictly a pipe bridge. It enforces rigid `STTIPCMessage` data contracts (`parse_stt_ipc_message()`) and uses synchronized pipe writes instead of ad-hoc worker threads.

---

## IPC Protocol

The parent process and Whisper daemon communicate across standard I/O pipes using line-delimited commands and JSON payloads:

### Commands (`stdin`)

- `START\n`: Opens the mic stream and buffers audio chunks.
- `STOP\n`: Halts recording, runs Whisper inference on the buffer, and returns transcribed text.
- `QUIT\n`: Shuts down the daemon process.

### Events (`stdout`)

- `{"type": "status", "status": "ready"}`: Whisper model is loaded; microphone is open.
- `{"type": "status", "status": "listening"}`: Audio capture is active.
- `{"type": "transcription", "text": "..."}`: Emits completed transcription.
- `{"type": "error", "message": "..."}`: Emits fatal runtime errors.

---

## Operational Lifecycle

1. **Lazy Initialization:** Citrine does not pre-warm Whisper on boot. `get_stt()` is a lazy singleton that launches the daemon on the first microphone toggle, keeping cold boot times under 1.5 seconds.
2. **Push-to-Talk Execution:**
   - The user clicks the mic button or hits the shortcut.
   - `STTController` sets `is_recording = True` and calls `engine.start()`.
   - Clicking again triggers `engine.stop()`.
   - The daemon emits transcription text over stdout, which `STTController` writes into the prompt input.
3. **Clean Teardown:** At shutdown, the manager sends `QUIT` and waits 5 seconds for a clean exit, then force-kills the process.

---

## Log Isolation

Because the IPC bridge parses stdout for JSON frames, library stdout chatter breaks parsing. The daemon sets `REALTIME_STT_NO_LOGS="1"` and redirects logging to disk:

- `.citrine/logs/realtimesst.log`: Upstream library debug logs.
- `.citrine/logs/stt_server.log`: Daemon stderr and crash tracebacks.
- `.citrine/logs/stt_init_error.txt`: Diagnostic artifact written if daemon setup fails.
