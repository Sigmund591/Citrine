# Citrine v0.1.0
# src/ui/widgets/banner.py
# Version: 2
# Purpose: Dynamic categorized boot dashboard for Citrine.

import os
from textual.app import ComposeResult
from textual.widgets import Static
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from rich.text import Text
from src.ui import theme
from typing import cast, Any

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
    """Dynamic categorized boot dashboard."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="dashboard-container"):
            # Left Pane: Identity & State
            with Vertical(id="dashboard-left"):
                yield Static(
                    f"[{theme.PRIMARY}]{WELCOME_HEADER}[/{theme.PRIMARY}]",
                    classes="dashboard-ascii",
                )

                app = cast(Any, self.app)

                model_name = "Unknown"
                if hasattr(app, "kernel") and getattr(app, "kernel", None):
                    model_name = app.kernel.config.get("model_synthesizer", "Unknown")

                workspace = "Unknown"
                if hasattr(app, "scribe") and getattr(app, "scribe", None):
                    workspace = str(app.scribe.workspace_root)

                session_id = getattr(app, "session_id", "Pending")
                if not session_id:
                    session_id = "Pending"

                info_text = Text.from_markup(
                    f"\n[{theme.PRIMARY}]{model_name}[/{theme.PRIMARY}] [{theme.TEXT_DIM}]· Model Synthesizer[/{theme.TEXT_DIM}]\n"
                    f"[{theme.TEXT_DIM}]{workspace}[/{theme.TEXT_DIM}]\n"
                    f"[{theme.TEXT_DIM}]Session: {session_id}[/{theme.TEXT_DIM}]"
                )
                yield Static(info_text, classes="dashboard-info")

            # Right Pane: Capabilities
            with Vertical(id="dashboard-right"):
                # Tools
                tools_text = Text.from_markup(
                    f"[bold {theme.PRIMARY}]Available Tools[/bold {theme.PRIMARY}]"
                )
                yield Static(tools_text, classes="dashboard-section-header")

                if (
                    hasattr(app, "tool_registry")
                    and getattr(app, "tool_registry", None)
                    and getattr(app.tool_registry, "tools", None)
                ):
                    tools = list(app.tool_registry.tools.keys())
                    grouped = {"file": [], "system": [], "other": []}
                    for t in tools:
                        if "file" in t or "dir" in t:
                            grouped["file"].append(t)
                        elif "bash" in t or "python" in t or "command" in t:
                            grouped["system"].append(t)
                        else:
                            grouped["other"].append(t)

                    tool_lines = []
                    if grouped["file"]:
                        tool_lines.append(
                            f"[{theme.TEXT_DIM}]file:[/{theme.TEXT_DIM}] "
                            + ", ".join(grouped["file"])
                        )
                    if grouped["system"]:
                        tool_lines.append(
                            f"[{theme.TEXT_DIM}]system:[/{theme.TEXT_DIM}] "
                            + ", ".join(grouped["system"])
                        )
                    if grouped["other"]:
                        tool_lines.append(
                            f"[{theme.TEXT_DIM}]other:[/{theme.TEXT_DIM}] "
                            + ", ".join(grouped["other"][:8])
                            + ("..." if len(grouped["other"]) > 8 else "")
                        )

                    yield Static("\n".join(tool_lines), classes="dashboard-list")
                else:
                    yield Static("Loading tools...", classes="dashboard-list")

                # Skills
                skills_text = Text.from_markup(
                    f"\n[bold {theme.PRIMARY}]Available Skills[/bold {theme.PRIMARY}]"
                )
                yield Static(skills_text, classes="dashboard-section-header")

                categories = {}
                if hasattr(app, "scribe") and getattr(app, "scribe", None):
                    # 1. Static playbooks from workspace skills directory
                    root_skills_dir = app.scribe.workspace_root / "skills"
                    if root_skills_dir.exists():
                        for skill_md in root_skills_dir.glob("**/SKILL.md"):
                            rel_path = skill_md.parent.relative_to(root_skills_dir)
                            parts = rel_path.parts
                            if not parts:
                                continue

                            cat = parts[0].replace("-", " ").title()
                            skill_name = (
                                "/".join(parts[1:]) if len(parts) > 1 else parts[0]
                            )

                            if cat not in categories:
                                categories[cat] = []
                            categories[cat].append(skill_name)

                    # 2. Dynamic learned skills
                    tools_dir = app.scribe.global_memory_dir / "tools"
                    if tools_dir.exists():
                        for root, _, files in os.walk(tools_dir):
                            for f in files:
                                if f.endswith(".md"):
                                    cat = "Dynamic"
                                    if cat not in categories:
                                        categories[cat] = []
                                    categories[cat].append(f.replace(".md", ""))

                if categories:
                    for cat, cat_skills in sorted(categories.items()):
                        yield Static(
                            f"[{theme.TEXT_DIM}]{cat}:[/{theme.TEXT_DIM}] "
                            + ", ".join(sorted(cat_skills)),
                            classes="dashboard-list",
                        )
                else:
                    yield Static(
                        f"[{theme.TEXT_DIM}]No skills permanently encoded yet.[/{theme.TEXT_DIM}]",
                        classes="dashboard-list",
                    )

                yield Static(
                    f"\n[{theme.TEXT_DIM}]Type /help for commands.[/{theme.TEXT_DIM}]",
                    classes="dashboard-footer",
                )


def create_banner_widget(width: int) -> Widget:
    """Create a responsive banner widget based on container width."""
    return DashboardWidget(id="welcome-banner", classes="banner")
