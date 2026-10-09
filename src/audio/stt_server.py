# Citrine
# src/audio/stt_server.py
# Purpose: Daemon process for RealtimeSTT to prevent GIL blocking the main asyncio loop.

import logging
import os
import sys
from pathlib import Path

# Ensure project root is on sys.path for standalone daemon invocation
_project_root = str(Path(__file__).resolve().parents[2])
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from src.audio.stt_engine import (
    CMD_QUIT,
    CMD_START,
    CMD_STOP,
    format_stt_ipc_message,
    make_error_message,
    make_status_message,
    make_transcription_message,
)
from src.core.paths import WORKSPACE_ROOT, get_logs_dir

os.environ["REALTIME_STT_NO_LOGS"] = "1"

# Route realtimestt logs to canonical logs dir
log_dir = get_logs_dir(WORKSPACE_ROOT)
log_dir.mkdir(parents=True, exist_ok=True)
log_file = log_dir / "realtimestt.log"

stt_logger = logging.getLogger("realtimestt")
stt_logger.setLevel(logging.DEBUG)
file_handler = logging.FileHandler(log_file)
file_handler.setLevel(logging.DEBUG)
file_log_format = (
    "%(asctime)s.%(msecs)03d - RealTimeSTT: %(name)s - %(levelname)s - %(message)s"
)
file_handler.setFormatter(
    logging.Formatter(file_log_format, datefmt="%Y-%m-%d %H:%M:%S")
)
stt_logger.addHandler(file_handler)

try:
    from RealtimeSTT import AudioToTextRecorder

    # Pre-warm the STT model
    kwargs = {
        "model": "tiny.en",
        "language": "en",
        "device": "cpu",
        "silero_sensitivity": 0.05,
        "no_log_file": True,
    }
    recorder = AudioToTextRecorder(**kwargs)  # type: ignore
    sys.stdout.write(format_stt_ipc_message(make_status_message("ready")))
    sys.stdout.flush()
except Exception as e:
    stt_logger.error(f"Init failed: {e}", exc_info=True)
    try:
        with open(os.path.join(log_dir, "stt_init_error.txt"), "w") as f:
            f.write(f"STT Server Error: {e}\n")
    except Exception:
        pass
    sys.stdout.write(
        format_stt_ipc_message(make_error_message(f"Init failed: {e}"))
    )
    sys.stdout.flush()
    sys.exit(1)

while True:
    try:
        line = sys.stdin.readline()
        if not line:
            break
        cmd = line.strip()
        if cmd == CMD_START:
            recorder.start()  # type: ignore
            sys.stdout.write(
                format_stt_ipc_message(make_status_message("listening"))
            )
            sys.stdout.flush()
        elif cmd == CMD_STOP:
            try:
                recorder.stop()  # type: ignore
                text = str(recorder.text() or "")  # type: ignore
                sys.stdout.write(
                    format_stt_ipc_message(make_transcription_message(text))
                )
                sys.stdout.flush()
            except Exception as e:
                sys.stdout.write(
                    format_stt_ipc_message(
                        make_error_message(f"Transcribe failed: {e}")
                    )
                )
                sys.stdout.flush()
        elif cmd == CMD_QUIT:
            break
    except Exception as e:
        sys.stdout.write(format_stt_ipc_message(make_error_message(str(e))))
        sys.stdout.flush()

try:
    recorder.shutdown()  # type: ignore
except Exception:
    pass
sys.exit(0)

