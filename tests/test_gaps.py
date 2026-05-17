import asyncio
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from src.ui.widgets.messages import ToolCallMessage, AgentMessage

class TestApp(App):
    CSS_PATH = "citrine.tcss"
    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="chat-timeline")

    def on_mount(self):
        timeline = self.query_one("#chat-timeline")
        timeline.mount(ToolCallMessage("list_dir", ".", 500, "success", 15))
        agent = AgentMessage(title="Agent", style="cyan")
        timeline.mount(agent)
        agent.content = "Streaming chunk..."

async def main():
    app = TestApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.1)
        # We just want to make sure it doesn't crash
        print("Success!")

if __name__ == "__main__":
    asyncio.run(main())
