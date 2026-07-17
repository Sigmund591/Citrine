# Citrine v0.2.0
# src/ui/widgets/session_panel.py
# Version: 3
# Purpose: Session panel with active session indicator, relative timestamps,
#          improved click handling, and empty state design.
#          v3: Better hover affordances, new-session indicator, optimized refresh.
#
# Owns:
#   - SessionPanel widget: session list rendering, click-to-load dispatch.
#   - SessionItem widget: individual session row with hover/active states.
#   - SessionSelected message (posted to app on click).
#
# Does NOT own:
#   - Session loading logic (SessionMixin in the app shell).
#   - Memory scribe or filesystem layout.

from datetime import datetime
from pathlib import Path
import re
from typing import cast, Any
from textual.binding import Binding
from textual.message import Message
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static
from src.ui import theme


def _relative_time(session_name: str) -> str:
    """Convert a session ID (YYYYMMDD_HHMMSS) to a relative time string."""
    try:
        dt = datetime.strptime(session_name, "%Y%m%d_%H%M%S")
        now = datetime.now()
        delta = now - dt

        if delta.days > 30:
            months = delta.days // 30
            return f"{months}mo ago"
        elif delta.days > 0:
            return f"{delta.days}d ago"
        elif delta.seconds > 3600:
            hours = delta.seconds // 3600
            return f"{hours}h ago"
        elif delta.seconds > 60:
            minutes = delta.seconds // 60
            return f"{minutes}m ago"
        else:
            return "just now"
    except ValueError:
        return session_name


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
        self._title_cache: dict[str, str] = {}
        self._last_session_ids: list[str] = []

    def action_focus_next_session(self) -> None:
        items = list(self.query(SessionItem))
        if not items:
            return
        focused = self.app.focused
        if isinstance(focused, SessionItem) and focused in items:
            idx = items.index(focused)
            items[(idx + 1) % len(items)].focus()
        else:
            items[0].focus()

    def action_focus_prev_session(self) -> None:
        items = list(self.query(SessionItem))
        if not items:
            return
        focused = self.app.focused
        if isinstance(focused, SessionItem) and focused in items:
            idx = items.index(focused)
            items[(idx - 1) % len(items)].focus()
        else:
            items[-1].focus()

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
        
        sessions_dir = self.workspace_root / ".citrine" / "sessions"
        if not sessions_dir.exists():
            # Only remount if the content has changed
            if self._last_session_ids != []:
                session_list.remove_children()
                session_list.mount(
                    Static(
                        f"[{theme.TEXT_DIM}]  No sessions yet[/{theme.TEXT_DIM}]",
                        classes="session-item",
                    )
                )
                self._last_session_ids = []
            return

        sessions = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )

        current_ids = [s.name for s in sessions]
        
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
                f"[{theme.TEXT_DIM}]({len(sessions)})[/{theme.TEXT_DIM}]"
            )
        except Exception:
            pass

        if not sessions:
            session_list.mount(
                Static(
                    f"[{theme.TEXT_DIM}]  No sessions yet[/{theme.TEXT_DIM}]",
                    classes="session-item",
                )
            )
            return

        for s in sessions:
            rel_time = _relative_time(s.name)
            is_active = s.name == active_id

            if s.name in self._title_cache:
                title = self._title_cache[s.name]
            else:
                title = s.name
                turns_dir = s / "turns"
                has_first_turn = False
                if turns_dir.exists():
                    turns = sorted(list(turns_dir.glob("turn_*")))
                    if turns:
                        first_turn = turns[0] / "turn.md"
                        if first_turn.exists():
                            has_first_turn = True
                            try:
                                content = first_turn.read_text(encoding="utf-8")
                                goal_match = re.search(
                                    r"\*\*User Goal:\*\*\s*(.*)", content
                                )
                                if goal_match:
                                    goal = goal_match.group(1).strip()
                                    if goal and goal != "Chat":
                                        # Truncate for the sidebar
                                        title = goal[:36] + (
                                            "…" if len(goal) > 36 else ""
                                        )
                            except Exception:
                                pass
                if has_first_turn:
                    self._title_cache[s.name] = title

            # Build the display text
            active_marker = f"[{theme.PRIMARY}]▸ [/{theme.PRIMARY}]" if is_active else "  "
            time_color = theme.PRIMARY if is_active else theme.TEXT_DIM

            item = SessionItem(
                renderable=(
                    f"{active_marker}[b]{title}[/b]\n"
                    f"  [{time_color}]{rel_time}[/{time_color}]"
                ),
                session_id=s.name,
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
