# Citrine v0.1.5
# src/agents/stagnation.py
# Purpose: Stagnant tool-call loop detection.
#
# Owns:
#   - The _sig() hashing function (tool_name + args → SHA1).
#   - Result normalization (strip digits) and result hashing.
#   - Sliding-window signature comparison across iterations.
#   - Repeat-count threshold and warning message generation.
#
# Does NOT own:
#   - Tool dispatch or execution (agent_loop.py).
#   - Appending the warning to the session log (caller's responsibility).
#   - UI notification of stagnation (caller calls ui.warn).

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional


def _sig(name: str, args: Any) -> str:
    """Stable hash of (tool_name, args) for repeat-call detection."""
    if isinstance(args, str):
        try:
            args = json.loads(args) if args else {}
        except json.JSONDecodeError:
            args = {"_raw": args}
    if not isinstance(args, dict):
        args = {"_value": str(args)}
    payload = f"{name}|{json.dumps(args, sort_keys=True, default=str)}"
    return hashlib.sha1(payload.encode()).hexdigest()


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
    _recent_sigs: list[list[str]] = field(default_factory=list)
    _repeat_count: int = 0
    _current_sigs: list[str] = field(default_factory=list)

    def record_call(self, tool_name: str, args: Any, result: str) -> None:
        """Record a (name, args, result) signature for the current iteration."""
        sig = _sig(tool_name, args)
        normalized_result = re.sub(r"\d+", "", result)
        result_hash = hashlib.sha1(normalized_result.encode("utf-8", errors="ignore")).hexdigest()
        self._current_sigs.append(f"{sig}|{result_hash}")

    def check_iteration(self) -> Optional[str]:
        """After all calls in an iteration, return a warning message or None."""
        current_sigs, self._current_sigs = self._current_sigs, []

        if current_sigs and current_sigs in self._recent_sigs:
            self._repeat_count += 1
        else:
            self._repeat_count = 0

        self._recent_sigs.append(current_sigs)
        if len(self._recent_sigs) > self.window_size:
            self._recent_sigs.pop(0)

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
