# Citrine v0.2.0
# src/ui/mixins/murmur_mixin.py
# Version: 1
# Purpose: Ambient murmur UI logic extracted from CitrineOS to keep the god
#          class smaller and this self-contained feature independently testable.
#
# Owns:
#   - Murmur timer lifecycle (start, stop, interval randomization).
#   - Murmur text rendering to the status bar.
#
# Does NOT own:
#   - StatusBar widget (status_bar.py).
#   - Agent state or session management.
#
# Usage:
#   class CitrineOS(UIBridgeMixin, MurmurMixin, App):
#       ...
#
# Requirements — the host class MUST provide these attributes:
#   self._status_bar    StatusBar widget (or None)
#   self._timeline      VerticalScroll widget (or None)
#   self._last_activity_time  float (updated by input handlers)
#   self.ui_bridge      UIBridgeMixin instance (usually self)
#   citrine_config      The src.core.config module
#   tts                 The src.audio.tts_engine.tts singleton

from __future__ import annotations

import logging
import random
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass  # Avoid circular imports from Textual

logger = logging.getLogger("citrine.murmur")


class MurmurMixin:
    """Mixin that handles ambient murmur display and optional TTS.

    Pull this into ``CitrineOS`` via the MRO:
        class CitrineOS(UIBridgeMixin, MurmurMixin, App): ...

    The mixin accesses the following attributes that are expected to be set by
    CitrineOS.__init__ / on_mount before any interval fires:
      - ``self._status_bar`` — the StatusBar widget
      - ``self._timeline``   — the VerticalScroll chat timeline
      - ``self._last_activity_time``  — float timestamp of last user action
      - ``self.ui_bridge``   — the UIBridgeMixin instance (usually self)
    """

    def _check_ambient_murmur(self) -> None:
        """Play a subtle murmur if the UI is idle for the configured threshold."""
        from src.core import config as citrine_config

        config_enabled = citrine_config.get("murmurs.enabled", False)
        if not config_enabled:
            return

        idle_threshold = int(citrine_config.get("murmurs.idle_threshold", 180))
        status_bar = getattr(self, "_status_bar", None)
        if status_bar is not None and status_bar.state == "Idle":
            if time.time() - getattr(self, "_last_activity_time", time.time()) > idle_threshold:
                if not hasattr(self, "_cached_murmurs"):
                    self._cached_murmurs = []
                    try:
                        import yaml
                        from src.core import config as citrine_config  # noqa: F811

                        install_dir: Path = getattr(self, "_install_dir", Path("."))
                        murmurs_file = install_dir / ".citrine" / "murmurs.yaml"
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

                # We are in the main UI thread (via set_interval), so mount directly
                timeline = getattr(self, "_timeline", None)
                if timeline is not None:
                    timeline.mount(murmur_msg)
                murmur_msg.finalize_stream()

                ui_bridge = getattr(self, "ui_bridge", None)
                if ui_bridge is not None:
                    ui_bridge._throttled_scroll(force=True)

                from src.core import config as citrine_config  # noqa: F811
                from src.audio.tts_engine import tts

                config_tts = citrine_config.get("murmurs.tts", False)
                if config_tts:
                    tts.speak(clean_text)
