# Speech-to-Text (STT) Engine

How Citrine handles push-to-talk voice transcription.

We run Whisper in a completely separate background process. If we ran continuous microphone capture and heavy ML audio inference in the main Python process, the Global Interpreter Lock (GIL) would completely freeze the terminal UI.

## Architecture

The system is split into three pieces:

```text
┌────────────────────────────────────────────────────────────────────────┐
│ UI Controller (src/ui/controllers/stt_controller.py)                   │
│ Manages the microphone button, pulse animation, and typing the text    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Python method calls
┌───────────────────────────────────▼────────────────────────────────────┐
│ Engine Manager (src/audio/stt_engine.py)                               │
│ The bridge. Starts the daemon and passes messages back and forth.      │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ JSON over stdin/stdout pipes
┌───────────────────────────────────▼────────────────────────────────────┐
│ Isolated Daemon Process (src/audio/stt_server.py)                      │
│ Runs Whisper (tiny.en on CPU) and actually listens to the microphone   │
└────────────────────────────────────────────────────────────────────────┘
```

## How They Talk to Each Other

Because the daemon is an entirely separate OS process, the manager and daemon communicate over standard input/output pipes using JSON.

**Commands Sent to Daemon (`stdin`)**

- `START\n`: Turn on the microphone and start recording.
- `STOP\n`: Stop recording and transcribe the audio buffer.
- `QUIT\n`: Shut down gracefully.

**Events Received from Daemon (`stdout`)**

- `{"type": "status", "status": "ready"}`: Whisper is loaded into memory.
- `{"type": "status", "status": "listening"}`: The microphone is active.
- `{"type": "transcription", "text": "..."}`: The transcribed text.
- `{"type": "error", "message": "..."}`: Something went wrong.

## How It Works in Practice

### 1. Fail Gracefully if Missing

Before trying to start the daemon, the manager checks if the `RealtimeSTT` library is installed. If you haven't installed the `[voice]` extras, it silently disables the microphone button instead of crashing the app.

### 2. Pre-Warm the Model

Loading Whisper takes a couple of seconds. Instead of making you wait the first time you click the microphone, we spawn the daemon in the background as soon as Citrine boots up. By the time you need it, the model is already waiting in memory.

### 3. Push-To-Talk Flow

1. **You click the microphone button:** The button turns red and starts pulsing. The manager sends a `START` command to the daemon.
2. **You click it again to stop:** The button resets. The manager sends a `STOP` command.
3. **The text arrives:** The daemon transcribes the audio and sends the JSON back. The UI controller grabs that text and types it directly into your prompt bar.

### 4. Clean Shutdown

When you close Citrine, the manager sends a `QUIT` command to the daemon and gives it 5 seconds to exit cleanly. If it hangs, we kill the process to make sure we don't leave zombie microphones listening in the background.

## Logging

Because we rely on standard output (`stdout`) to pass JSON messages back to the main app, we absolutely cannot let the STT libraries print normal debug logs, or they will corrupt the JSON stream.

We force the libraries to stay quiet (`REALTIME_STT_NO_LOGS="1"`) and route all logs directly to disk:

- `.citrine/logs/realtimesst.log`: Internal Whisper library logs.
- `.citrine/logs/stt_server.log`: Subprocess crash logs (`stderr`).
- `.citrine/logs/stt_init_error.txt`: Details if the daemon completely fails to start.
