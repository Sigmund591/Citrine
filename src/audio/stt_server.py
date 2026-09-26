# Citrine v0.3.0
# src/audio/stt_server.py
# Purpose: Daemon process for RealtimeSTT to prevent GIL blocking the main asyncio loop.

import json
import logging
import os
import sys

os.environ["REALTIME_STT_NO_LOGS"] = "1"

# Route realtimestt logs to .citrine/logs
log_dir = os.path.join(os.getcwd(), ".citrine", "logs")
os.makedirs(log_dir, exist_ok=True)
log_file = os.path.join(log_dir, "realtimesst.log")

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
    print(json.dumps({"type": "status", "status": "ready"}), flush=True)
except Exception as e:
    stt_logger.error(f"Init failed: {e}", exc_info=True)
    try:
        with open(os.path.join(log_dir, "stt_init_error.txt"), "w") as f:
            f.write(f"STT Server Error: {e}\n")
    except Exception:
        pass
    print(json.dumps({"type": "error", "message": f"Init failed: {e}"}), flush=True)
    sys.exit(1)

while True:
    try:
        line = sys.stdin.readline()
        if not line:
            break
        cmd = line.strip()
        if cmd == "START":
            recorder.start()  # type: ignore
            print(json.dumps({"type": "status", "status": "listening"}), flush=True)
        elif cmd == "STOP":
            try:
                recorder.stop()  # type: ignore
                text = recorder.text()  # type: ignore
                print(json.dumps({"type": "transcription", "text": text}), flush=True)
            except Exception as e:
                print(
                    json.dumps({"type": "error", "message": f"Transcribe failed: {e}"}),
                    flush=True,
                )
        elif cmd == "QUIT":
            break
    except Exception as e:
        print(json.dumps({"type": "error", "message": str(e)}), flush=True)

try:
    recorder.shutdown()  # type: ignore
except Exception:
    pass
sys.exit(0)
