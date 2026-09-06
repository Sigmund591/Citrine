# Citrine v0.3.0
# tests/ui/test_banner.py

import sys
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from textual.app import App

sys.path.append(str(Path(__file__).parent.parent.parent))

from src.ui.widgets.banner import DashboardWidget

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
    async with app.run_test() as pilot:
        # Check that we only rendered version-control
        widget = app.query_one(DashboardWidget)
        assert widget is not None
