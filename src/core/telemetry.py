# Citrine v0.0.1
# src/core/telemetry.py
# Version: 1
# Purpose: Records structured session events to JSONL telemetry sidecar files.
# Primary: TelemetryEmitter - Appends stage events without crashing the active session.

import json
import datetime
import threading
import queue
import logging
from pathlib import Path

logger = logging.getLogger("citrine.telemetry")

def calculate_metrics(duration: float, prompt_tokens: int, completion_tokens: int, context_limit: int) -> dict:
    tps = completion_tokens / duration if duration > 0 else 0.0
    filled_pct = prompt_tokens / context_limit if context_limit > 0 else 0.0
    return {
        "tps": tps,
        "context_filled_pct": filled_pct
    }


class TelemetryEmitter:
    """
    Writes structured Heartbeat events to a JSONL sidecar file alongside the global state.
    Uses asynchronous batching via a background thread to prevent blocking the UI.
    Records errors via logging rather than silent failures.
    """

    def __init__(self, turn_id: str, turns_folder: str):
        if not isinstance(turn_id, str):
            turn_id = str(turn_id)
        self.turn_id = turn_id
        
        # Path validation
        turns_path = Path(turns_folder).resolve()
        self._path = turns_path / f"turn_{turn_id}_telemetry.jsonl"
        
        # Use direct sync writes instead of a background thread
        pass

    def emit(self, event: str, **data) -> None:
        """Queues an event for asynchronous writing."""
        if not isinstance(event, str):
            logger.warning(f"Invalid telemetry event type: {type(event)}. Event must be a string.")
            return

        record: dict = {
            "event": event,
            "turn_id": self.turn_id,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        if data:
            record["data"] = data
            
        try:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError as e:
            logger.warning(f"Telemetry write failed for turn {self.turn_id}: {e}")

    def stop(self) -> None:
        """No-op. Thread has been removed."""
        pass

class RotatingJsonlLogger:
    """Thread-safe, rotating JSONL sidecar writer. Prevents disk bloat from infinite appending."""
    def __init__(self, filepath: Path, max_bytes: int = 5 * 1024 * 1024):
        self.filepath = Path(filepath)
        self.max_bytes = max_bytes
        self._lock = threading.Lock()

    def log(self, **data) -> None:
        if "timestamp" not in data:
            data["timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        line = json.dumps(data) + "\n"
        
        with self._lock:
            try:
                if self.filepath.exists() and self.filepath.stat().st_size >= self.max_bytes:
                    backup = self.filepath.with_suffix(".jsonl.1")
                    if backup.exists():
                        backup.unlink()
                    self.filepath.rename(backup)
                
                with open(self.filepath, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass
