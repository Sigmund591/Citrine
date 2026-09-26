# Citrine v0.3.0
# src/ui/widgets/status_bar.py
# Purpose: Inline status bar with animated spinner, live TPS, context gauge,
#          and turn counter. Sits above the prompt bar to show real-time agent state.
#          Redesigned with clearer visual hierarchy and a model name pill.
#

from textual.app import ComposeResult
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Label

from src.ui.theme import BORDER_SUBTLE, TEXT_DIM, phase_style, status_color


class StatusBar(Widget):
    """Inline status bar with animated spinner during inference."""

    SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    state = reactive("Idle")
    tps = reactive(0.0)
    ctx_pct = reactive(0.0)
    turn_display = reactive(1)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._spinner_index = 0
        self._spinner_timer = None

    def compose(self) -> ComposeResult:
        from typing import Any, cast

        from src.core import config as citrine_config

        # Get the model name from kernel or citrine config
        model_name = "Unknown"
        app = cast(Any, self.app)
        if hasattr(app, "kernel") and app.kernel:
            model_name = app.kernel.config.get("citrine_model", "")
        if not model_name or model_name == "Unknown":
            model_name = (
                citrine_config.get("kernel.citrine_model")
                or citrine_config.get("citrine_model")
                or "Unknown"
            )

        # Trim model name to keep the bar compact
        display_name = model_name
        if len(display_name) > 24:
            display_name = display_name[:22] + "…"

        yield Label(f" {display_name} ", id="status-model", classes="status-model-pill")
        yield Label("│", classes="status-separator")
        yield Label("● Idle", id="status-state")
        yield Label("│", classes="status-separator")
        yield Label(f"[{TEXT_DIM}]T01[/{TEXT_DIM}]", id="status-turn")
        yield Label("│", classes="status-separator")
        yield Label(self._format_ctx(0.0), id="status-ctx")
        yield Label("│", classes="status-separator")
        yield Label(self._format_tps(0.0), id="status-tps")

    def update_model(self, model_name: str) -> None:
        """Update the model name pill dynamically (e.g. after model switch)."""
        display_name = model_name
        if len(display_name) > 24:
            display_name = display_name[:22] + "…"
        try:
            label = self.query_one("#status-model", Label)
            label.update(f" {display_name} ")
        except Exception:
            pass

    def watch_state(self, new_state: str) -> None:
        """Start/stop the spinner animation when agent state changes."""
        if new_state == "Idle":
            if self._spinner_timer is not None:
                self._spinner_timer.stop()
                self._spinner_timer = None
                self._spinner_index = 0
                self._update_state_label()
        else:
            if self._spinner_timer is None:
                self._spinner_timer = self.set_interval(1 / 12, self._tick_spinner)
            self._update_state_label()

    def _tick_spinner(self) -> None:
        self._spinner_index = (self._spinner_index + 1) % len(self.SPINNER_FRAMES)
        self._update_state_label()

    def _update_state_label(self) -> None:
        idle = self.state == "Idle"
        # Colors come from the shared phase_style helper (single source of truth).
        color, _static_icon = phase_style(self.state)
        # StatusBar uses its own spinner glyph when not idle.
        icon = "●" if idle else self.SPINNER_FRAMES[self._spinner_index]
        self.query_one("#status-state", Label).update(
            f"[{color}]{icon} {self.state}[/{color}]"
        )

    def watch_turn_display(self, turn: int) -> None:
        self.query_one("#status-turn", Label).update(
            f"[{TEXT_DIM}]T{turn:02d}[/{TEXT_DIM}]"
        )

    def _format_tps(self, tps_val: float) -> str:
        if tps_val <= 0:
            return f"[{TEXT_DIM}]tok/s —[/{TEXT_DIM}]"
        ratio = 1.0 - min(tps_val / 15.0, 1.0)
        tps_color = status_color(ratio)
        return f"tok/s [{tps_color}][bold]{tps_val:.1f}[/bold][/{tps_color}]"

    def watch_tps(self, new_tps: float) -> None:
        self.query_one("#status-tps", Label).update(self._format_tps(new_tps))

    def _format_ctx(self, pct: float) -> str:
        pct_int = int(pct * 100)
        gauge_width = 8
        filled = int(gauge_width * min(pct, 1.0))
        empty = gauge_width - filled
        bar_color = status_color(pct)
        bar = f"[{bar_color}]{'█' * filled}[/{bar_color}][{BORDER_SUBTLE}]{'░' * empty}[/{BORDER_SUBTLE}]"
        return f"ctx {bar} [{bar_color}]\\[{pct_int}%][/{bar_color}]"

    def watch_ctx_pct(self, new_pct: float) -> None:
        self.query_one("#status-ctx", Label).update(self._format_ctx(new_pct))
