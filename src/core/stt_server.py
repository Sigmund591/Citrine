import sys
import json
import os
import traceback
import pyaudio

os.environ["REALTIME_STT_NO_LOGS"] = "1"

try:
    from RealtimeSTT import AudioToTextRecorder

    # Pre-warm the STT model
    recorder = AudioToTextRecorder(
        model="tiny.en", language="en", device="cpu", silero_sensitivity=0.05
    )
    print(json.dumps({"type": "status", "status": "ready"}), flush=True)
except Exception as e:
    print(json.dumps({"type": "error", "message": f"Init failed: {e}"}), flush=True)
    sys.exit(1)

while True:
    try:
        line = sys.stdin.readline()
        if not line:
            break
        cmd = line.strip()
        if cmd == "START":
            recorder.start()
            print(json.dumps({"type": "status", "status": "listening"}), flush=True)
        elif cmd == "STOP":
            try:
                recorder.stop()
                text = recorder.text()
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
    recorder.shutdown()
except:
    pass
sys.exit(0)
