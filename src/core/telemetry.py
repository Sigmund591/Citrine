# Citrine v0.3.0
# src/core/telemetry.py
# Purpose: Records structured session events to JSONL telemetry sidecar files.
# Primary: TelemetryEmitter - Appends stage events without crashing the active session.

import json
import datetime
import logging
from pathlib import Path

logger = logging.getLogger("citrine.telemetry")


def calculate_metrics(
    duration: float, prompt_tokens: int, completion_tokens: int, context_limit: int
) -> dict:
    tps = completion_tokens / duration if duration > 0 else 0.0
    filled_pct = prompt_tokens / context_limit if context_limit > 0 else 0.0
    return {"tps": tps, "context_filled_pct": filled_pct}


class TelemetryEmitter:
    """
    Writes structured Heartbeat events to a JSONL sidecar file alongside the global state.
    Records events synchronously; file I/O is fast enough that it does not noticeably block the UI.
    Records errors via logging rather than silent failures.
    """

    def __init__(self, turn_id: str, turns_folder: str):
        if not isinstance(turn_id, str):
            turn_id = str(turn_id)
        self.turn_id = turn_id

        # Path validation
        turns_path = Path(turns_folder).resolve()
        self._path = turns_path / f"turn_{turn_id}_telemetry.jsonl"

    def emit(self, event: str, **data) -> None:
        """Writes an event synchronously to the telemetry sidecar file."""
        if not isinstance(event, str):
            logger.warning(
                f"Invalid telemetry event type: {type(event)}. Event must be a string."
            )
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
