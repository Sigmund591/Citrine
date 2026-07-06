# Citrine v0.1.5
# tests/test_daemon_logic.py
# Version: 1
import time
from pathlib import Path
from src.daemon import IdleDaemon

d = IdleDaemon(Path("/mnt/860Evo/Projects/Citrine/Citrine-main"))
sessions = d.get_unconsolidated_sessions()
print("Sessions:", sessions)

count = len(sessions)
current_time = time.time()
latest_time = 0.0
for session in sessions:
    for file in session.rglob("*"):
        try:
            if file.is_file() and file.stat().st_mtime > latest_time:
                latest_time = file.stat().st_mtime
        except OSError:
            pass
age_of_last_turn = current_time - latest_time if latest_time > 0 else 0
print("Age:", age_of_last_turn)

from src.kernel.kernel_adapter import KernelAdapter
kernel = KernelAdapter()
memory_cfg = kernel.full_config.get("memory", {})
idle_timeout = int(memory_cfg.get("dream_idle_timeout", 600))
print("Timeout:", idle_timeout)
print("Trigger?", count >= 1 and age_of_last_turn > idle_timeout)
