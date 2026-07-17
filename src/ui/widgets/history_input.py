# Citrine v0.2.0
# src/ui/widgets/history_input.py
# Version: 1
# Purpose: Input widget with persistent file-backed history navigation.
#
# Owns:
#   - HistoryInput widget: TextArea subclass with up/down arrow history.
#   - File-backed history persistence (load/save to disk).
#
# Does NOT own:
#   - Prompt bar layout (composed by main.py).
#   - Agent dispatch or session management.

from pathlib import Path
from textual.binding import Binding
from textual.widgets import TextArea
from textual.message import Message
from textual import events


class HistoryInput(TextArea):
    """Input widget with persistent file-backed history navigation."""

    class Submitted(Message):
        def __init__(self, input: "HistoryInput", value: str) -> None:
            self.input = input
            self.value = value
            super().__init__()

    BINDINGS = [
        Binding("up", "history_prev", show=False),
        Binding("down", "history_next", show=False),
    ]

    def __init__(self, history_file: Path, **kwargs):
        super().__init__(**kwargs)
        self.history_file = history_file
        self.prompt_history: list[str] = self._load_history()
        self.history_index: int = len(self.prompt_history)
        self._draft: str = ""
        self.show_line_numbers = False

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, val: str) -> None:
        self.text = val

    def render_line(self, y: int):
        if self.content_size.width == 0:
            from textual.strip import Strip
            return Strip([])
        return super().render_line(y)

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            self.post_message(self.Submitted(self, self.value))
        elif event.key == "shift+enter":
            event.prevent_default()
            event.stop()
            # Textual TextArea uses insert to add text
            self.replace("\n", self.cursor_location, self.cursor_location)
        elif event.key == "tab":
            slash_hints = getattr(self.app, "_slash_hints", None)
            if slash_hints and getattr(slash_hints, "display", False):
                cmd = slash_hints.current_command()
                if cmd:
                    self.value = cmd + " "
                    event.prevent_default()
                    event.stop()
                    return
            await super()._on_key(event)
        else:
            await super()._on_key(event)

    def _load_history(self) -> list[str]:
        try:
            if self.history_file.exists():
                lines = self.history_file.read_text(encoding="utf-8").splitlines()
                return [ln for ln in lines if ln.strip()]
        except OSError:
            pass
        return []

    def append_history(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if text.startswith("/"):
            self.history_index = len(self.prompt_history)
            return
        if self.prompt_history and self.prompt_history[-1] == text:
            self.history_index = len(self.prompt_history)
            return
        self.prompt_history.append(text)
        try:
            with open(self.history_file, "a", encoding="utf-8") as f:
                f.write(text.replace("\n", " ") + "\n")
        except OSError:
            pass
        self.history_index = len(self.prompt_history)

    def action_history_prev(self) -> None:
        slash_hints = getattr(self.app, "_slash_hints", None)
        if slash_hints and getattr(slash_hints, "display", False):
            slash_hints.action_select_prev()
            return

        if not self.prompt_history:
            return
        if self.history_index == len(self.prompt_history):
            self._draft = self.value
        if self.history_index > 0:
            self.history_index -= 1
            self.value = self.prompt_history[self.history_index]
            self.move_cursor((self.document.line_count, 0))

    def action_history_next(self) -> None:
        slash_hints = getattr(self.app, "_slash_hints", None)
        if slash_hints and getattr(slash_hints, "display", False):
            slash_hints.action_select_next()
            return

        if self.history_index < len(self.prompt_history):
            self.history_index += 1
            if self.history_index == len(self.prompt_history):
                self.value = self._draft
            else:
                self.value = self.prompt_history[self.history_index]
            self.move_cursor((self.document.line_count, 0))
