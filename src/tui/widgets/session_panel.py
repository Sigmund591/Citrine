# Citrine v0.5.0
# src/tui/widgets/session_panel.py
# Purpose: Session panel with active session indicator, relative timestamps,
#          improved click handling, and empty state design.
#          v3: Better hover affordances, new-session indicator, optimized refresh.
#

from pathlib import Path
from typing import Any, cast

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Static

from src.memory.session_store import (
    _SESSION_TITLE_CACHE,
    list_disk_sessions,
    relative_time,
)
from src.tui import theme

_relative_time = relative_time


class SessionItem(Static):
    can_focus = True

    BINDINGS = [
        Binding("enter", "select_session", "Select", show=False),
    ]

    def __init__(self, renderable: str, session_id: str, is_active: bool = False, **kwargs):
        super().__init__(renderable, **kwargs)
        self._session_id = session_id
        if is_active:
            self.add_class("session-item-active")

    def action_select_session(self) -> None:
        """Post the selection message when Enter is pressed on a focused session."""
        try:
            panel = self.app.query_one(SessionPanel)
            panel.post_message(SessionPanel.SessionSelected(self._session_id))
        except Exception:
            pass


class SessionPanel(Vertical):
    BINDINGS = [
        Binding("j", "focus_next_session", "Next Session", show=False),
        Binding("k", "focus_prev_session", "Prev Session", show=False),
    ]

    def __init__(self, workspace_root: Path, **kwargs):
        super().__init__(**kwargs)
        self.workspace_root = workspace_root
        self._title_cache: dict[str, str] = _SESSION_TITLE_CACHE
        self._last_session_ids: list[str] = []

    def _focus_session(self, direction: int) -> None:
        items = list(self.query(SessionItem))
        if not items:
            return
        focused = self.app.focused
        if isinstance(focused, SessionItem) and focused in items:
            idx = items.index(focused)
            items[(idx + direction) % len(items)].focus()
        else:
            items[0 if direction > 0 else -1].focus()

    def action_focus_next_session(self) -> None:
        self._focus_session(1)

    def action_focus_prev_session(self) -> None:
        self._focus_session(-1)

    def compose(self) -> ComposeResult:
        yield Static(
            f"[bold {theme.TEXT_DIM}]SESSIONS[/bold {theme.TEXT_DIM}]",
            classes="session-panel-title",
        )
        yield VerticalScroll(id="session-list")

    def on_mount(self) -> None:
        self.load_sessions()

    def load_sessions(self) -> None:
        session_list = self.query_one("#session-list", VerticalScroll)
        disk_sessions = list_disk_sessions(self.workspace_root)
        current_ids = [s["id"] for s in disk_sessions]

        # Determine the active session ID from the app
        active_id = None
        try:
            app = cast(Any, self.app)
            active_id = getattr(app, "session_id", None)
        except Exception:
            pass

        # Skip remount if nothing changed (prevents flicker)
        if current_ids == self._last_session_ids and not self._needs_active_update(active_id):
            return
        self._last_session_ids = current_ids

        session_list.remove_children()

        # Update title with session count
        try:
            title_widget = self.query_one(".session-panel-title", Static)
            title_widget.update(
                f"[bold {theme.TEXT_DIM}]SESSIONS[/bold {theme.TEXT_DIM}] "
                f"[{theme.TEXT_DIM}]({len(disk_sessions)})[/{theme.TEXT_DIM}]"
            )
        except Exception:
            pass

        if not disk_sessions:
            session_list.mount(
                Static(
                    f"[{theme.TEXT_DIM}]  No sessions yet[/{theme.TEXT_DIM}]",
                    classes="session-item",
                )
            )
            return

        for s in disk_sessions:
            s_id = s["id"]
            rel_time = s["relative_time"]
            title = s["title"]
            if len(title) > 36:
                title = title[:36] + "…"
            is_active = s_id == active_id

            # Build the display text
            active_marker = f"[{theme.PRIMARY}]▸ [/{theme.PRIMARY}]" if is_active else "  "
            time_color = theme.PRIMARY if is_active else theme.TEXT_DIM

            item = SessionItem(
                renderable=(
                    f"{active_marker}[b]{title}[/b]\n"
                    f"  [{time_color}]{rel_time}[/{time_color}]"
                ),
                session_id=s_id,
                is_active=is_active,
                classes="session-item",
            )
            session_list.mount(item)

    def _needs_active_update(self, active_id: str | None) -> bool:
        """Check if the active session marker needs updating."""
        try:
            for item in self.query(SessionItem):
                is_active = item._session_id == active_id
                has_active_class = item.has_class("session-item-active")
                if is_active != has_active_class:
                    return True
        except Exception:
            pass
        return False

    class SessionSelected(Message):
        def __init__(self, session_id: str):
            self.session_id = session_id
            super().__init__()

    def on_click(self, event) -> None:
        # Walk up the widget tree to find a SessionItem ancestor
        target = event.widget
        while target is not None:
            if isinstance(target, SessionItem):
                self.post_message(self.SessionSelected(target._session_id))
                return
            if isinstance(target, SessionPanel):
                break
            target = getattr(target, "parent", None)
