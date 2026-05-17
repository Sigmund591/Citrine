from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from src.ui.widgets.messages import ToolCallMessage

class TestApp(App):
    CSS_PATH = "citrine.tcss"
    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="chat-timeline")

    def on_mount(self):
        timeline = self.query_one("#chat-timeline")
        timeline.mount(ToolCallMessage("list_dir", ".", 500, "success", 15))
        timeline.mount(ToolCallMessage("test_tool", "", 123, "error", None))

if __name__ == "__main__":
    TestApp().run()
