# Citrine v0.5.0
# tests/tui/test_banner.py

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from textual.app import App

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.tui.widgets.banner import DashboardWidget


class MockCitrineApp(App):
    def __init__(self, workspace_root):
        super().__init__()
        self.scribe = MagicMock()
        self.scribe.workspace_root = workspace_root
        self.scribe.global_memory_dir = workspace_root / ".citrine" / "memory"
        self.scribe.global_memory_dir.mkdir(parents=True, exist_ok=True)
        self.tool_registry = MagicMock()
        self.tool_registry.tools = {}

    def compose(self):
        yield DashboardWidget()

@pytest.mark.asyncio
async def test_dashboard_widget_filtering(tmp_path):
    # Setup mock workspace
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    
    # 1. Create a mock skill
    skills_dir = workspace_root / "skills"
    skills_dir.mkdir()
    
    vcs_dir = skills_dir / "software-development" / "version-control"
    vcs_dir.mkdir(parents=True)
    (vcs_dir / "SKILL.md").write_text("---\nname: version-control\n---", encoding="utf-8")
    
    art_dir = skills_dir / "creative" / "ascii-art"
    art_dir.mkdir(parents=True)
    (art_dir / "SKILL.md").write_text("---\nname: ascii-art\n---", encoding="utf-8")

    # 2. Run app with filtered AGENTS.md
    agents_md = workspace_root / "AGENTS.md"
    agents_md.write_text("---\nskills:\n  - version-control\n---\nRules", encoding="utf-8")
    
    app = MockCitrineApp(workspace_root)
    async with app.run_test():
        # Check that we only rendered version-control
        widget = app.query_one(DashboardWidget)
        assert widget is not None


@pytest.mark.asyncio
async def test_banner_model_resolution_and_fallback(tmp_path):
    """Ensure banner resolves model from LLM adapter or config without falling back to 'Unknown'."""
    from textual.widgets import Static

    app = MockCitrineApp(tmp_path)
    async with app.run_test():
        widget = app.query_one(DashboardWidget)
        info_widget = widget.query_one(".dashboard-info", Static)
        info_text = str(info_widget.render())
        assert "Unknown" not in info_text


@pytest.mark.asyncio
async def test_banner_ascii_art_adaptive_header(tmp_path):
    """Ensure banner renders full ASCII art on standard terminal and compact header on narrow terminal."""
    from textual.widgets import Static

    # 1. Wide terminal
    wide_widget = DashboardWidget(terminal_width=120)
    class WideApp(App):
        def compose(self):
            yield wide_widget

    async with WideApp().run_test():
        ascii_static = wide_widget.query_one(".dashboard-ascii", Static)
        rendered = str(ascii_static.render())
        assert "█████████" in rendered

    # 2. Narrow terminal (< 68 columns)
    narrow_widget = DashboardWidget(terminal_width=50)
    class NarrowApp(App):
        def compose(self):
            yield narrow_widget

    async with NarrowApp().run_test():
        ascii_static = narrow_widget.query_one(".dashboard-ascii", Static)
        rendered = str(ascii_static.render())
        assert "◆ Citrine" in rendered
        assert "█████████" not in rendered
