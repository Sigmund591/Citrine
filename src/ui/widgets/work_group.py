# Citrine v0.2.0
# src/ui/widgets/work_group.py
# Purpose: Collapsible container that groups all intermediate "work" widgets
#          (thinking, tool calls, system messages) between a user prompt and
#          the final agent response. Allows the user to collapse the entire
#          block into a single summary line.
#
# Owns:
#   - WorkGroup widget: expand/collapse state, tool count tracking, finalize.
#   - _WorkGroupHeader: click-isolated header that toggles expansion.
#   - mount_work_widget(): adding children to the content container.
#   - strip_last_agent_message(): removing duplicate streaming panel.
#
# Does NOT own:
#   - Work group lifecycle (bridge.py manages open/close via prepare_turn
#     and present_turn_response).
#   - Child widget types (messages.py, tool terminals).

import time
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, Horizontal
from textual.widgets import Label
from textual.reactive import reactive
from src.ui import theme


class _WorkGroupHeader(Horizontal):
    """Clickable header row for the WorkGroup. Clicks here toggle the group;
    clicks inside the content area are left alone for child widgets."""

    def on_click(self, event) -> None:
        event.stop()  # Prevent bubbling to parent/children
        if isinstance(self.parent, WorkGroup):
            self.parent.expanded = not self.parent.expanded


class WorkGroup(Vertical):
    """
    A collapsible container that groups all intermediate work widgets
    (thinking blocks, tool call terminals, system messages, directory trees)
    between a user prompt and the final agent response.

    When collapsed, shows a single summary line with tool count and elapsed time.
    When expanded, shows all the individual widgets as normal.
    """

    expanded = reactive(True)
    can_focus = True

    BINDINGS = [
        Binding("enter", "toggle_expand", "Expand/collapse", show=False),
        Binding("space", "toggle_expand", "Expand/collapse", show=False),
    ]

    def __init__(self, turn_number: int = 0, **kwargs):
        super().__init__(**kwargs)
        self.turn_number = turn_number
        self._start_time = time.monotonic()
        self._tool_count = 0
        self._is_finalized = False

    def compose(self) -> ComposeResult:
        self._chevron = Label("▼", classes="work-group-chevron text-dim")
        self._summary = Label(
            f"[{theme.TEXT_DIM}]{theme.ICON_WORK} Working...[/{theme.TEXT_DIM}]",
            classes="work-group-summary",
        )
        yield _WorkGroupHeader(self._chevron, self._summary, classes="work-group-header")
        self._content = Vertical(classes="work-group-content")
        yield self._content

    def mount_work_widget(self, widget) -> None:
        """Mount a widget inside this work group's content container."""
        self._content.mount(widget)
        if type(widget).__name__ == "ToolTerminalWidget":
            self._tool_count += 1
        self._update_summary()

    def _update_summary(self) -> None:
        elapsed = time.monotonic() - self._start_time
        tool_label = "tool" if self._tool_count == 1 else "tools"
        self._summary.update(
            f"[{theme.TEXT_DIM}]{theme.ICON_WORK} Working... ({self._tool_count} {tool_label} · {elapsed:.1f}s)[/{theme.TEXT_DIM}]"
        )

    def strip_agent_messages(self, final_content: str = "") -> None:
        """Remove the AgentMessage that matches the final response content.

        Leaves intermediate chatty messages and tool-call JSON preserved 
        chronologically inside the WorkGroup, while stripping the duplicate
        final response before it is mounted on the timeline.
        """
        if not final_content:
            return
            
        from src.ui.widgets.messages import AgentMessage
        try:
            for child in list(self._content.children):
                if isinstance(child, AgentMessage) and child.content.strip() == final_content.strip():
                    child.remove()
        except Exception as e:
            import logging
            logging.getLogger("citrine.ui.work_group").debug(
                "strip_agent_messages failed: %s", e, exc_info=True
            )

    def finalize(self) -> None:
        """Mark the work group as complete and collapse it."""
        if self._is_finalized:
            return
        self._is_finalized = True
        elapsed = time.monotonic() - self._start_time
        tool_label = "tool" if self._tool_count == 1 else "tools"

        # Format elapsed time nicely
        if elapsed >= 60:
            time_str = f"{elapsed / 60:.1f}m"
        else:
            time_str = f"{elapsed:.1f}s"

        self._summary.update(
            f"[{theme.TEXT_DIM}]{theme.ICON_SUCCESS} Completed ({self._tool_count} {tool_label} · {time_str})[/{theme.TEXT_DIM}]"
        )
        self.expanded = False

    def action_toggle_expand(self) -> None:
        self.expanded = not self.expanded

    # No on_click here — _WorkGroupHeader handles header clicks,
    # and child widgets in _content handle their own clicks without interference.

    def watch_expanded(self, expanded: bool) -> None:
        try:
            self._chevron.update("▼" if expanded else "▶")
        except Exception:
            pass
        try:
            self._content.display = expanded
        except Exception:
            pass
