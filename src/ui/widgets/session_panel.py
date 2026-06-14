# Citrine v0.1.0
# src/ui/widgets/session_panel.py
# Version: 1
# Purpose: Session panel widget for Textual UI, displaying saved sessions with ability to switch and manage them.

from pathlib import Path
import re
from textual.message import Message
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static


class SessionItem(Static):
    def __init__(self, renderable: str, session_id: str, **kwargs):
        super().__init__(renderable, **kwargs)
        self._session_id = session_id


class SessionPanel(Vertical):
    def __init__(self, workspace_root: Path, **kwargs):
        super().__init__(**kwargs)
        self.workspace_root = workspace_root

    def compose(self) -> ComposeResult:
        yield Static("SESSIONS", classes="session-panel-title")
        yield VerticalScroll(id="session-list")

    def on_mount(self) -> None:
        self.load_sessions()

    def load_sessions(self) -> None:
        session_list = self.query_one("#session-list", VerticalScroll)
        session_list.remove_children()

        sessions_dir = self.workspace_root / ".citrine" / "sessions"
        if not sessions_dir.exists():
            return

        sessions = sorted(
            [d for d in sessions_dir.iterdir() if d.is_dir()],
            key=lambda x: x.name,
            reverse=True,
        )
        for s in sessions:
            title = s.name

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
                                    title = goal[:40] + (
                                        "..." if len(goal) > 40 else ""
                                    )
                        except Exception:
                            pass

            # Create the session item widget
            item = SessionItem(
                renderable=f"[b]{title}[/b]\n[dim]{s.name}[/dim]",
                session_id=s.name,
                classes="session-item",
            )
            session_list.mount(item)

    class SessionSelected(Message):
        def __init__(self, session_id: str):
            self.session_id = session_id
            super().__init__()

    def on_click(self, event) -> None:
        target = event.widget
        if target and isinstance(target, SessionItem):
            self.post_message(self.SessionSelected(target._session_id))
