# Citrine v0.0.1
# src/ui/widgets/banner.py
# Version: 2
# Purpose: Dynamic Hermes-style boot dashboard for Citrine.

import os
from textual.app import ComposeResult
from textual.widgets import Static
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from rich.text import Text
from src.ui import theme

WELCOME_HEADER = """\
   █████████   ███   █████               ███                     
  ███░░░░░███ ░░░   ░░███               ░░░                      
 ███     ░░░  ████  ███████   ████████  ████  ████████    ██████ 
░███         ░░███ ░░░███░   ░░███░░███░░███ ░░███░░███  ███░░███
░███          ░███   ░███     ░███ ░░░  ░███  ░███ ░███ ░███████ 
░░███     ███ ░███   ░███ ███ ░███      ░███  ░███ ░███ ░███░░░  
 ░░█████████  █████  ░░█████  █████     █████ ████ █████░░██████ 
  ░░░░░░░░░  ░░░░░    ░░░░░  ░░░░░     ░░░░░ ░░░░ ░░░░░  ░░░░░░  """

class DashboardWidget(Widget):
    """Dynamic Hermes-style boot dashboard."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="dashboard-container"):
            # Left Pane: Identity & State
            with Vertical(id="dashboard-left"):
                yield Static(f"[{theme.AMBER}]{WELCOME_HEADER}[/{theme.AMBER}]", classes="dashboard-ascii")
                
                model_name = "Unknown"
                if hasattr(self.app, "kernel") and getattr(self.app, "kernel", None):
                    model_name = self.app.kernel.config.get("model_synthesizer", "Unknown") # type: ignore
                
                workspace = "Unknown"
                if hasattr(self.app, "scribe") and getattr(self.app, "scribe", None):
                    workspace = str(self.app.scribe.workspace_root) # type: ignore
                
                session_id = getattr(self.app, "session_id", "Pending")
                if not session_id:
                    session_id = "Pending"
                
                info_text = Text.from_markup(
                    f"\n[{theme.AMBER}]{model_name}[/{theme.AMBER}] [{theme.DIM}]· Model Synthesizer[/{theme.DIM}]\n"
                    f"[{theme.DIM}]{workspace}[/{theme.DIM}]\n"
                    f"[{theme.DIM}]Session: {session_id}[/{theme.DIM}]"
                )
                yield Static(info_text, classes="dashboard-info")

            # Right Pane: Capabilities
            with Vertical(id="dashboard-right"):
                # Tools
                tools_text = Text.from_markup(f"[bold {theme.AMBER}]Available Tools[/bold {theme.AMBER}]")
                yield Static(tools_text, classes="dashboard-section-header")
                
                if hasattr(self.app, "tool_registry") and getattr(self.app, "tool_registry", None):
                    tools = list(self.app.tool_registry.tools.keys()) # type: ignore
                    grouped = {"file": [], "system": [], "other": []}
                    for t in tools:
                        if "file" in t or "dir" in t: grouped["file"].append(t)
                        elif "bash" in t or "python" in t or "command" in t: grouped["system"].append(t)
                        else: grouped["other"].append(t)
                    
                    tool_lines = []
                    if grouped["file"]: tool_lines.append(f"[{theme.DIM}]file:[/{theme.DIM}] " + ", ".join(grouped["file"]))
                    if grouped["system"]: tool_lines.append(f"[{theme.DIM}]system:[/{theme.DIM}] " + ", ".join(grouped["system"]))
                    if grouped["other"]: tool_lines.append(f"[{theme.DIM}]other:[/{theme.DIM}] " + ", ".join(grouped["other"][:8]) + ("..." if len(grouped["other"]) > 8 else ""))
                    
                    yield Static("\n".join(tool_lines), classes="dashboard-list")
                else:
                    yield Static("Loading tools...", classes="dashboard-list")
                
                # Skills
                skills_text = Text.from_markup(f"\n[bold {theme.AMBER}]Available Skills[/bold {theme.AMBER}]")
                yield Static(skills_text, classes="dashboard-section-header")
                
                skills = []
                if hasattr(self.app, "scribe") and getattr(self.app, "scribe", None):
                    tools_dir = self.app.scribe.global_memory_dir / "tools" # type: ignore
                    if tools_dir.exists():
                        for root, _, files in os.walk(tools_dir):
                            for f in files:
                                if f.endswith(".md"):
                                    skills.append(f.replace(".md", ""))
                
                if skills:
                    # Group them broadly by alphabet or just list them if few
                    yield Static(f"[{theme.DIM}]learned:[/{theme.DIM}] " + ", ".join(skills), classes="dashboard-list")
                else:
                    yield Static(f"[{theme.DIM}]No skills permanently encoded yet.[/{theme.DIM}]", classes="dashboard-list")
                
                yield Static(f"\n[{theme.DIM}]Type /help for commands.[/{theme.DIM}]", classes="dashboard-footer")


def create_banner_widget(width: int) -> Widget:
    """Create a responsive banner widget based on container width."""
    return DashboardWidget(id="welcome-banner", classes="banner")
