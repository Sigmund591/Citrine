# Citrine v0.2.0
# src/ui/controllers/murmur_controller.py
# Purpose: Ambient murmur UI logic and optional TTS controller.

from __future__ import annotations

import logging
import random
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from main import CitrineOS

logger = logging.getLogger("citrine.murmur")


class MurmurController:
    """Controls ambient murmur display and optional TTS when the UI is idle."""

    def __init__(self, app: CitrineOS, install_dir: Path):
        self.app = app
        self.install_dir = install_dir
        self._cached_murmurs: list[str] = []

    def check_ambient(self) -> None:
        """Play a subtle murmur if the UI is idle for the configured threshold."""
        from src.core import config as citrine_config

        config_enabled = citrine_config.get("murmurs.enabled", False)
        if not config_enabled:
            return

        idle_threshold = int(citrine_config.get("murmurs.idle_threshold", 180))
        status_bar = getattr(self.app, "_status_bar", None)
        if status_bar is not None and status_bar.state == "Idle":
            last_activity = getattr(self.app, "_last_activity_time", time.time())
            if time.time() - last_activity > idle_threshold:
                if not self._cached_murmurs:
                    try:
                        import yaml

                        murmurs_file = self.install_dir / ".citrine" / "murmurs.yaml"
                        if murmurs_file.exists():
                            with open(murmurs_file, "r", encoding="utf-8") as f:
                                data = yaml.safe_load(f)
                                if data and isinstance(data, dict) and "murmurs" in data:
                                    self._cached_murmurs = data["murmurs"]
                    except Exception as e:
                        logger.error(f"Failed to load murmurs.yaml: {e}")

                    if not self._cached_murmurs:
                        self._cached_murmurs = ["[dim]✦ Citrine is stagnant.[/dim]"]

                selected = random.choice(self._cached_murmurs)

                clean_text = re.sub(r"\[dim\]|\[/dim\]|✦|⚙|⚡|✿", "", selected).strip()
                if "\n" in clean_text:
                    first_line, rest = clean_text.split("\n", 1)
                    if first_line.strip().endswith(":"):
                        clean_text = rest.strip()
                if not clean_text.endswith("..."):
                    clean_text += "..."

                from src.ui.widgets.messages import ThinkingMessage

                murmur_msg = ThinkingMessage(content=clean_text, title="Citrine (Ambient)")

                # Mount directly on UI thread
                timeline = getattr(self.app, "_timeline", None)
                if timeline is not None:
                    timeline.mount(murmur_msg)
                murmur_msg.finalize_stream()

                ui_bridge = getattr(self.app, "ui_bridge", None)
                if ui_bridge is not None:
                    ui_bridge._throttled_scroll(force=True)

                from src.audio.tts_engine import tts

                config_tts = citrine_config.get("murmurs.tts", False)
                if config_tts:
                    tts.speak(clean_text)
