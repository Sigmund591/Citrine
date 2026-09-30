# Citrine v0.5.0
# src/tui/messages.py

from textual.message import Message


class StatusUpdate(Message):
    """Agent phase change."""
    def __init__(self, state: str | None = None, tps: float | None = None,
                 ctx_pct: float | None = None):
        super().__init__()
        self.state = state
        self.tps = tps
        self.ctx_pct = ctx_pct

class StreamBegin(Message):
    """Open a new streaming panel."""
    def __init__(self, title: str, kind: str, style: str):
        super().__init__()
        self.title = title
        self.kind = kind
        self.style = style

class StreamChunk(Message):
    """Append text to the active streaming panel."""
    def __init__(self, text: str):
        super().__init__()
        self.text = text

class StreamFinalize(Message):
    """Close the active streaming panel."""
    pass

class MountTerminal(Message):
    """Create a tool execution terminal widget."""
    def __init__(self, tool_call_id: str, tool_name: str, target: str):
        super().__init__()
        self.tool_call_id = tool_call_id
        self.tool_name = tool_name
        self.target = target

class TerminalOutput(Message):
    """Write text to a tool terminal."""
    def __init__(self, tool_call_id: str, text: str):
        super().__init__()
        self.tool_call_id = tool_call_id
        self.text = text

class ToolCallComplete(Message):
    """Mark a tool call as finished."""
    def __init__(self, tool_name: str, target: str, status: str, tool_call_id: str = ""):
        super().__init__()
        self.tool_name = tool_name
        self.target = target
        self.status = status
        self.tool_call_id = tool_call_id

class ToolBudgetUpdate(Message):
    """Update the tool budget display."""
    def __init__(self, used: int, total: int):
        super().__init__()
        self.used = used
        self.total = total

class SystemNotice(Message):
    """Display an info/warning/error message."""
    def __init__(self, text: str, level: str = "info"):
        super().__init__()
        self.text = text
        self.level = level

class TurnResponse(Message):
    """Mount the final response and close the work group."""
    def __init__(self, content: str, title: str, next_steps: list[str] | None = None):
        super().__init__()
        self.content = content
        self.title = title
        self.next_steps = next_steps

class PrepareTurn(Message):
    """Open a new work group for a turn."""
    def __init__(self, turn_number: int):
        super().__init__()
        self.turn_number = turn_number

class ReenableInput(Message):
    """Re-enable the prompt bar after turn completion."""
    pass

class EndWorkGroup(Message):
    """Emergency work group close."""
    def __init__(self, final_content: str = ""):
        super().__init__()
        self.final_content = final_content

class PrintStaticMessage(Message):
    """Print an arbitrary static widget/text."""
    def __init__(self, content):
        super().__init__()
        self.content = content

class PrintUserMessage(Message):
    """Print the user's input."""
    def __init__(self, msg: str, timestamp: str):
        super().__init__()
        self.msg = msg
        self.timestamp = timestamp

class PrintTurnHeader(Message):
    """Print a new turn boundary."""
    def __init__(self, turn_number: int, timestamp: str):
        super().__init__()
        self.turn_number = turn_number
        self.timestamp = timestamp

class PrintDirectoryTree(Message):
    """Print a directory tree widget."""
    def __init__(self, path: str, content: str):
        super().__init__()
        self.path = path
        self.content = content

class PrintSimpleTelemetry(Message):
    """Update status bar telemetry."""
    def __init__(self, telemetry: dict):
        super().__init__()
        self.telemetry = telemetry

class SetTurn(Message):
    """Set the active turn ID and skill on the panel."""
    def __init__(self, turn_id: str, skill: str):
        super().__init__()
        self.turn_id = turn_id
        self.skill = skill

