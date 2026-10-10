# Citrine
# src/agents/turn_budget.py
# Purpose: Single source of truth for turn quotas, iteration limits, stuck detection,
#          and the stranded counter (`TurnBudget.record_strand_and_check_terminal()`, `reset_strand()`).

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["TurnBudget"]


@dataclass
class TurnBudget:
    """State machine for turn budget tracking.

    Encapsulates soft limit, hard limit (2× soft), max iterations,
    stranded count, and tools_used into one object with explicit
    properties instead of ad-hoc comparisons scattered across run_loop.
    """

    soft_limit: int = 15
    hard_limit: int = 30
    max_iterations: int = 20
    tools_used: int = 0
    stranded_count: int = 0

    # --- Boolean properties ---

    @property
    def soft_exhausted(self) -> bool:
        return self.tools_used >= self.soft_limit

    @property
    def hard_exhausted(self) -> bool:
        return self.tools_used >= self.hard_limit

    def is_exhausted(self, iteration: int) -> bool:
        """True when the loop should strip tools from the next request."""
        return iteration >= self.max_iterations - 1 or self.hard_exhausted

    # --- Mutation methods ---

    def use_tool(self) -> int:
        """Increment and return new tools_used count."""
        self.tools_used += 1
        return self.tools_used

    def force_exhaust(self) -> None:
        """Set tools_used to the hard limit to prevent further dispatch."""
        self.tools_used = self.hard_limit

    def record_strand_and_check_terminal(self) -> bool:
        """Increment stranded count and return True if terminally stuck (> 3)."""
        self.stranded_count += 1
        return self.stranded_count > 3

    def reset_strand(self) -> None:
        """Reset stranded count after progress is made."""
        self.stranded_count = 0
