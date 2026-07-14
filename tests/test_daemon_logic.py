# Citrine v0.1.5
# tests/test_daemon_logic.py
# Version: 1
import time
from pathlib import Path
from src.daemon import IdleDaemon

def test_daemon_logic(tmp_path):
    d = IdleDaemon(tmp_path)
    sessions = d.get_unconsolidated_sessions()
    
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

    from src.kernel.kernel_adapter import KernelAdapter
    kernel = KernelAdapter()
    memory_cfg = kernel.full_config.get("memory", {})
    idle_timeout = int(memory_cfg.get("dream_idle_timeout", 600))

    assert count == 0  # Expected for a new tmp_path
    
