# Citrine v0.1.0
# src/ui/widgets/session_panel.py
# Version: 2
# Purpose: Session panel with active session indicator, relative timestamps,
#          improved click handling, and empty state design.

from datetime import datetime
from pathlib import Path
import re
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
    def __init__(self, renderable: str, session_id: str, is_active: bool = False, **kwargs):
        super().__init__(renderable, **kwargs)
        self._session_id = session_id
        if is_active:
            self.add_class("session-item-active")


class SessionPanel(Vertical):
    def __init__(self, workspace_root: Path, **kwargs):
        super().__init__(**kwargs)
        self.workspace_root = workspace_root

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
        session_list.remove_children()

        sessions_dir = self.workspace_root / ".citrine" / "sessions"
        if not sessions_dir.exists():
            session_list.mount(
                Static(
                    f"[{theme.TEXT_DIM}]  No sessions yet[/{theme.TEXT_DIM}]",
                    classes="session-item",
                )
            )
            return

        sessions = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )

        if not sessions:
            session_list.mount(
                Static(
                    f"[{theme.TEXT_DIM}]  No sessions yet[/{theme.TEXT_DIM}]",
                    classes="session-item",
                )
            )
            return

        # Determine the active session ID from the app
        active_id = None
        try:
            from typing import cast, Any
            app = cast(Any, self.app)
            active_id = getattr(app, "session_id", None)
        except Exception:
            pass

        for s in sessions:
            title = s.name
            rel_time = _relative_time(s.name)
            is_active = s.name == active_id

            # Try to extract the first prompt
            turns_dir = s / "turns"
            if turns_dir.exists():
                turns = sorted(list(turns_dir.glob("turn_*")))
                if turns:
                    first_turn = turns[0] / "turn.md"
                    if first_turn.exists():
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
