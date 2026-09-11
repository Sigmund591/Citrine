# Speech-to-Text (STT) Engine

> Real-time voice transcription in Citrine using Whisper and process-isolated IPC.

## Overview

The STT system in Citrine provides push-to-talk voice transcription without sacrificing UI responsiveness. The core architectural constraint is **process isolation**: running continuous microphone capture and Whisper model inference inside a completely separate background OS process prevents Python's Global Interpreter Lock (GIL) and CPU audio processing from freezing Textual's async event loop.

---

## Architecture

The STT subsystem spans three coordinated layers:

```text
┌────────────────────────────────────────────────────────────────────────┐
│ UI Controller Layer (src/ui/controllers/stt_controller.py)            │
│ STTController: #stt-toggle button, pulse interval timer, text append  │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ in-process method calls
┌───────────────────────────────────▼────────────────────────────────────┐
│ Engine Manager Layer (src/audio/stt_engine.py)                         │
│ LocalSTT singleton: Pre-warmup thread, dependency probe, stdin/stdout  │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ JSON-line IPC (stdin / stdout pipes)
┌───────────────────────────────────▼────────────────────────────────────┐
│ Isolated Daemon Process (src/audio/stt_server.py)                      │
│ RealtimeSTT AudioToTextRecorder (Whisper tiny.en on CPU)              │
└────────────────────────────────────────────────────────────────────────┘
```

| Component | Location | Responsibility |
| :--- | :--- | :--- |
| **`STTController`** | [`src/ui/controllers/stt_controller.py`](src/ui/controllers/stt_controller.py) | Attached to `CitrineOS` (`self.stt`). Manages `#stt-toggle` button states, CSS pulse animation, and thread-safe text injection into the active prompt input. |
| **`LocalSTT`** | [`src/audio/stt_engine.py`](src/audio/stt_engine.py) | Lazy-initialized singleton manager in the main process. Owns the daemon subprocess lifecycle, dependency probing, pre-warming, and standard I/O communication. |
| **`stt_server.py`** | [`src/audio/stt_server.py`](src/audio/stt_server.py) | Isolated daemon process running `RealtimeSTT.AudioToTextRecorder` (`tiny.en` on CPU). |

---

## Communication Protocol

The main process and the background daemon communicate over standard I/O pipes (`stdin` and `stdout`) using line-delimited JSON IPC.

### Commands Sent to Daemon (`stdin`)

- `START\n`: Activates the microphone and begins continuous audio recording.
- `STOP\n`: Stops the microphone and triggers Whisper transcription of the recorded audio buffer.
- `QUIT\n`: Instructs the daemon to gracefully shut down the recorder and terminate.

### Events Received from Daemon (`stdout`)

- `{"type": "status", "status": "ready"}`: The Whisper model is loaded into memory and ready for recording.
- `{"type": "status", "status": "listening"}`: The microphone recording loop is active.
- `{"type": "transcription", "text": "..."}`: The transcribed text output from the recorded audio.
- `{"type": "error", "message": "..."}`: Initialization or transcription error trace.

---

## Lifecycle & Operational Flow

### 1. Optional Dependency Probing

`LocalSTT` safely inspects the runtime environment before attempting to start the daemon:

```python
try:
    import importlib
    importlib.import_module("RealtimeSTT")
except ImportError:
    logger.info("STT disabled: missing package 'RealtimeSTT'. Install with: pip install -e '.[voice]'")
    return
```

If the `[voice]` extras are not installed, STT is cleanly disabled without raising errors or launching failed subprocesses.

### 2. Lazy Initialization & Pre-Warming

- The `LocalSTT` instance is managed as a lazy singleton via `get_stt()`.
- On creation, it launches a background thread (`STT_Warmup`) that spawns `stt_server.py` via `subprocess.Popen`.
- This pre-warms the Whisper model in the background during application boot or idle UI navigation, eliminating cold-start latency when the user first engages voice input.
- A `threading.Event` (`self._ready`) ensures that if the user clicks recording before model loading finishes, the `START` command waits gracefully for model readiness.

### 3. Push-To-Talk (PTT) UI Flow

1. **User Clicks `#stt-toggle`**:
   - `CitrineOS` delegates the button event to `self.stt.toggle(event.button)`.
   - The button switches from default `🎙️` to error variant `🛑` with class `.stt-recording`.
   - `STTController` schedules a periodic pulse timer (`set_interval(0.75, toggle_pulse)`) toggling `.stt-recording-pulse` for visual feedback.
   - Status bar updates to `"Listening..."`.
   - `LocalSTT.start_listening()` issues `START\n` to the daemon's `stdin`.

2. **User Clicks Stop / Releases PTT**:
   - `self.stt.toggle()` detects `stt._is_listening` is active.
   - The pulse timer is cancelled, and button styling resets to default `🎙️`.
   - Status bar updates to `"Idle"`.
   - `LocalSTT.stop_listening()` sends `STOP\n` to the daemon.

3. **Transcription Injection**:
   - `stt_server.py` transcribes the buffer with `recorder.text()` and writes `{"type": "transcription", "text": "..."}\n` to `stdout`.
   - `LocalSTT._read_loop` parses the JSON line and invokes `on_text_callback(text)`.
   - `STTController` marshals the text to Textual's UI thread via `app.call_from_thread(self.handle_transcription, text)`.
   - `handle_transcription()` appends the transcribed phrase to `self.app._history_input.value` and advances the cursor to the end (`action_cursor_line_end()`).

### 4. Graceful Shutdown

When Citrine exits (via `action_exit_app()` in `main.py`):

- `get_stt().shutdown()` sends `QUIT\n` to the daemon process.
- The manager waits up to 5.0 seconds for the process to exit cleanly (`process.wait(timeout=5.0)`).
- If the subprocess fails to terminate within the timeout, `process.kill()` issues a `SIGKILL` backstop.
- Standard error log file handles are closed.

---

## Logging & Diagnostics

To keep `stdout` dedicated strictly to JSON-line IPC, `stt_server.py` silences default library console logging with `REALTIME_STT_NO_LOGS="1"` and routes its internal logs to disk:

- `.citrine/logs/realtimesst.log`: Internal `RealtimeSTT` library debug logging.
- `.citrine/logs/stt_server.log`: Subprocess `stderr` stream captured by the main application.
- `.citrine/logs/stt_init_error.txt`: Fatal daemon initialization failure details.
