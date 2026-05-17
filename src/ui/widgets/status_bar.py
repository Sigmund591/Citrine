# Citrine v0.0.1
# src/widgets/status_bar.py
# Version: 1
# Purpose: Top status bar with animated spinner, live TPS, context gauge.

from textual.app import ComposeResult
from textual.reactive import reactive
from textual.widgets import Label
from textual.widget import Widget
from src.ui.theme import GREEN, YELLOW, DIM, RED, RULE, phase_style


class StatusBar(Widget):
    """Top status bar with animated spinner during inference."""

    SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    state = reactive("Idle")
    tps = reactive(0.0)
    ctx_pct = reactive(0.0)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._spinner_index = 0
        self._spinner_timer = None

    def compose(self) -> ComposeResult:
        # Get the model name from the app's kernel config
        model_name = "Unknown"
        from typing import cast, Any
        app = cast(Any, self.app)
        if hasattr(app, "kernel") and app.kernel:
            model_name = app.kernel.config.get("model_synthesizer", "Unknown")
            
        yield Label(f"⚡ {model_name}", id="status-model", classes="status-model-name")
        yield Label("┊", classes="status-separator")
        yield Label("● Idle", id="status-state")
        yield Label("┊", classes="status-separator")
        yield Label("Ctx: [0%]", id="status-ctx")
        yield Label("┊", classes="status-separator")
        yield Label("TPS: 0.0", id="status-tps")
        yield Label("┊", classes="status-separator")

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

    def watch_tps(self, new_tps: float) -> None:
        tps_color = GREEN if new_tps >= 10 else (YELLOW if new_tps >= 3 else DIM)
        self.query_one("#status-tps", Label).update(
            f"TPS: [{tps_color}][bold]{new_tps:.1f}[/bold][/{tps_color}]"
        )

    def watch_ctx_pct(self, new_pct: float) -> None:
        pct = int(new_pct * 100)
        gauge_width = 8
        filled = int(gauge_width * min(new_pct, 1.0))
        empty = gauge_width - filled

        if pct < 60:
            bar_color = GREEN
        elif pct < 85:
            bar_color = YELLOW
        else:
            bar_color = RED

        bar = f"[{bar_color}]{'█' * filled}[/{bar_color}][{RULE}]{'░' * empty}[/{RULE}]"
        self.query_one("#status-ctx", Label).update(
            f"Ctx: {bar} [{bar_color}]\\[{pct}%][/{bar_color}]"
        )
