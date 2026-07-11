# Speech-to-Text (STT) Engine

The STT system in Citrine (`src/core/stt_engine.py` and `src/core/stt_server.py`) provides real-time voice transcription using Whisper. The core design principle is **process isolation** to prevent Python's Global Interpreter Lock (GIL) from freezing the main async Textual event loop.

## Architecture

The system is split into two components:

1. **`LocalSTT` (`stt_engine.py`)**: A thread-safe, lazy-initialized manager running in the main application process.
2. **`stt_server.py`**: A completely isolated background daemon process running `RealtimeSTT` with Whisper (`tiny.en` on CPU).

### Communication Protocol

The main process and the background daemon communicate entirely via `stdin` and `stdout` using JSON-line IPC (Inter-Process Communication).

**Commands sent to server (`stdin`):**

- `START\n`: Starts the microphone and processing loop (Push-To-Talk active).
- `STOP\n`: Stops the microphone and triggers transcription of the recorded audio buffer.
- `QUIT\n`: Gracefully terminates the daemon process.

**Events received from server (`stdout`):**

- `{"type": "status", "status": "ready"}`: The Whisper model is loaded into memory and ready for commands.
- `{"type": "status", "status": "listening"}`: The microphone is active.
- `{"type": "transcription", "text": "..."}`: The transcription result of the recorded audio.
- `{"type": "error", "message": "..."}`: Any failure during initialization or transcription.

## Lifecycle Management

### 1. Lazy Initialization (Pre-warming)

The `LocalSTT` instance is instantiated as a singleton on the first call to `get_stt()`. Upon creation, it immediately launches `stt_server.py` via `subprocess.Popen` in a background thread. This "pre-warms" the Whisper model while the user is navigating the UI, ensuring transcription starts instantly when they actually press the Push-To-Talk button.

### 2. Synchronization & Safety

- **Threading**: The server startup, reading from `stdout` (the `_read_loop`), and sending commands to `stdin` are all wrapped in daemon threads. This ensures Textual's event loop never blocks waiting for I/O.
- **Locking**: A `threading.Lock` protects `self._process` to prevent concurrent writes to `stdin`.
- **Event Synchronization**: A `threading.Event` (`self._ready`) forces the `START` command to wait if the user presses PTT before the Whisper model has finished loading into memory.

### 3. Graceful Shutdown

The application should call `shutdown()` on exit. This sends the `QUIT` signal. If the subprocess fails to exit within 5 seconds, a `SIGKILL` is issued. A `__del__` fallback exists for safety, though explicit shutdown is preferred.

## Logging

To keep stdout clean for IPC, the background `stt_server.py` configures `RealtimeSTT` to silence standard logs (`REALTIME_STT_NO_LOGS="1"`) and routes its internal debug output to a dedicated file: `.citrine/logs/realtimesst.log`. The main process also writes server stderr to `.citrine/logs/stt_server.log` and maintains local IPC traces in `.citrine/logs/stt_debug.txt`.
