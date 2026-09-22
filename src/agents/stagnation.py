# Citrine v0.3.0
# src/agents/stagnation.py
# Purpose: Stagnant tool-call loop detection.
#

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

import orjson


def _sig(name: str, args: Any) -> str:
    """Stable string key of (tool_name, args) for repeat-call detection."""
    if isinstance(args, str):
        try:
            args = orjson.loads(args) if args else {}
        except Exception:
            args = {"_raw": args}
    if not isinstance(args, dict):
        args = {"_value": str(args)}
    serialized = orjson.dumps(args, option=orjson.OPT_SORT_KEYS, default=str).decode()
    return f"{name}|{serialized}"


@dataclass
class StagnationDetector:
    """Detects stagnant tool-call loops: the same (tool, args) producing the
    same result, repeated across consecutive iterations.

    Stateful for the lifetime of one turn — construct one instance per
    `run_loop` call. Call `record_call()` for every tool dispatched within an
    iteration, then `check_iteration()` once after all calls in that
    iteration finish (skip it entirely on the final_answer/budget-blown
    paths, since the turn ends right after and a fresh detector is created
    for the next one).
    """

    threshold: int = 2
    window_size: int = 4
    _recent_sigs: deque[list[str]] = field(default_factory=deque)
    _repeat_count: int = 0
    _current_sigs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self._recent_sigs, deque) or self._recent_sigs.maxlen != self.window_size:
            self._recent_sigs = deque(self._recent_sigs, maxlen=self.window_size)

    def record_call(self, tool_name: str, args: Any, result: str) -> None:
        """Record a (name, args, result) signature for the current iteration."""
        sig = _sig(tool_name, args)
        normalized_result = re.sub(r"\d+", "", result)[:500]
        self._current_sigs.append(f"{sig}|{normalized_result}")

    def check_iteration(self) -> Optional[str]:
        """After all calls in an iteration, return a warning message or None."""
        current_sigs, self._current_sigs = self._current_sigs, []

        if current_sigs and current_sigs in self._recent_sigs:
            self._repeat_count += 1
        else:
            self._repeat_count = 0

        self._recent_sigs.append(current_sigs)

        if self._repeat_count >= self.threshold:
            warning = (
                "STAGNANT LOOP DETECTED: You executed the exact same sequence of tools "
                f"{self._repeat_count + 1} times consecutively, and the outputs were IDENTICAL every time. "
                "If you are polling for a change, the state has not changed. If you made a typo, you failed to correct it. "
                "Do not repeat this action again immediately. Rethink your approach."
            )
            self._repeat_count = 0
            return warning
        return None
