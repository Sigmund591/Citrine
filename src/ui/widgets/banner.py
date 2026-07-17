# Citrine v0.2.0
# src/ui/widgets/banner.py
# Version: 4
# Purpose: Compact, elegant boot dashboard with keyboard shortcut reference.
#          v4: Refined info display, better visual balance, cleaner tool/skill listing.
#
# Owns:
#   - WelcomeBanner widget: ASCII art, system info, keybind grid.
#   - Dashboard layout (left/right columns, section headers).
#
# Does NOT own:
#   - Runtime agent state (that's AgentStatePanel).
#   - Theme tokens (imports from theme.py).

import os
from textual.app import ComposeResult
from textual.widgets import Static
from textual.containers import Horizontal, Vertical, Grid
from textual.widget import Widget
from rich.text import Text
from src.ui import theme
from typing import cast, Any

# WE DO NOT CHANGE THIS HEADER. 
# THIS IS THE 'WELCOME HEADER MAKE IT WORK OR I WILL HUNT YOU DOWN!!!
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
    """Compact boot dashboard with system info, tools, skills, and keybinds."""

    def __init__(self, terminal_width: int = 120, **kwargs):
        super().__init__(**kwargs)
        self._terminal_width = terminal_width

    def compose(self) -> ComposeResult:
        with Horizontal(id="dashboard-container"):
            # Left Pane: Identity & State
            with Vertical(id="dashboard-left"):
                if self._terminal_width >= 80:
                    yield Static(
                        f"[{theme.PRIMARY}]{WELCOME_HEADER}[/{theme.PRIMARY}]",
                        classes="dashboard-ascii",
                    )
                else:
                    yield Static(
                        f"[bold {theme.PRIMARY}]◆ Citrine[/bold {theme.PRIMARY}] "
                        f"[{theme.TEXT_DIM}]· Agentic AI Framework[/{theme.TEXT_DIM}]",
                        classes="dashboard-ascii",
                    )

                app = cast(Any, self.app)

                model_name = "Unknown"
                if hasattr(app, "kernel") and getattr(app, "kernel", None):
                    model_name = app.kernel.config.get("citrine_model", "Unknown")

                workspace = "Unknown"
                if hasattr(app, "scribe") and getattr(app, "scribe", None):
                    workspace = str(app.scribe.workspace_root)

                session_id = getattr(app, "session_id", "Pending")
                if not session_id:
                    session_id = "Pending"

                info_text = Text.from_markup(
                    f"[{theme.PRIMARY}]{model_name}[/{theme.PRIMARY}]\n\n"
                    f"[{theme.TEXT_DIM}]workspace: {workspace}[/{theme.TEXT_DIM}]"
                )
                yield Static(info_text, classes="dashboard-info")

                # Keyboard shortcuts quick-reference
                with Vertical(classes="dashboard-keybinds"):
                    yield Static(
                        Text.from_markup(f"[{theme.TEXT_DIM}]Shortcuts[/{theme.TEXT_DIM}]"),
                    )
                    with Grid(classes="dashboard-keybind-grid"):
                        keybinds = [
                            ("Ctrl+C", "Quit"),
                            ("Ctrl+L", "Clear chat"),
                            ("Ctrl+B", "Toggle sidebar"),
                            ("Ctrl+Y", "Copy last"),
                            ("Ctrl+R", "Read aloud"),
                            ("Esc", "Abort"),
                            ("↑ / ↓", "History"),
                            ("/help", "Commands"),
                        ]
                        for key, desc in keybinds:
                            yield Static(
                                f"[{theme.PRIMARY}]{key}[/{theme.PRIMARY}]",
                                classes="keybind-key",
                            )
                            yield Static(
                                f"[{theme.TEXT_DIM}]{desc}[/{theme.TEXT_DIM}]",
                                classes="keybind-desc",
                            )

            # Right Pane: Capabilities
            with Vertical(id="dashboard-right"):
                # Tools
                tools_text = Text.from_markup(
                    f"[bold {theme.TEXT_DIM}]AVAILABLE TOOLS[/bold {theme.TEXT_DIM}]"
                )
                yield Static(tools_text, classes="dashboard-section-header")

                if (
                    hasattr(app, "tool_registry")
                    and getattr(app, "tool_registry", None)
                    and hasattr(app.tool_registry, "unlocked_tools")
                ):
                    tools = sorted(list(app.tool_registry.unlocked_tools))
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
                            f"[{theme.ACCENT}]file[/{theme.ACCENT}]  "
                            + f"[{theme.TEXT_DIM}]"
                            + ", ".join(grouped["file"])
                            + f"[/{theme.TEXT_DIM}]"
                        )
                    if grouped["system"]:
                        tool_lines.append(
                            f"[{theme.ACCENT}]sys[/{theme.ACCENT}]   "
                            + f"[{theme.TEXT_DIM}]"
                            + ", ".join(grouped["system"])
                            + f"[/{theme.TEXT_DIM}]"
                        )
                    if grouped["other"]:
                        display_tools = grouped["other"][:10]
                        suffix = f" +{len(grouped['other']) - 10}" if len(grouped["other"]) > 10 else ""
                        tool_lines.append(
                            f"[{theme.ACCENT}]ext[/{theme.ACCENT}]   "
                            + f"[{theme.TEXT_DIM}]"
                            + ", ".join(display_tools)
                            + suffix
                            + f"[/{theme.TEXT_DIM}]"
                        )

                    yield Static("\n".join(tool_lines), classes="dashboard-list")
                else:
                    yield Static(
                        f"[{theme.TEXT_DIM}]No tools unlocked.[/{theme.TEXT_DIM}]",
                        classes="dashboard-list",
                    )

                # Skills
                skills_text = Text.from_markup(
                    f"\n[bold {theme.TEXT_DIM}]SKILLS[/bold {theme.TEXT_DIM}]"
                )
                yield Static(skills_text, classes="dashboard-section-header")

                allowed_skills = None
                categories = {}
                if hasattr(app, "scribe") and getattr(app, "scribe", None):
                    # Check AGENTS.md for a skills filter list
                    agents_md = app.scribe.workspace_root / "AGENTS.md"
                    if agents_md.exists():
                        try:
                            raw_content = agents_md.read_text(encoding="utf-8")
                            stripped = raw_content.lstrip()
                            if stripped.startswith("---"):
                                parts = stripped.split("---", 2)
                                if len(parts) >= 3:
                                    import yaml
                                    meta = yaml.safe_load(parts[1]) or {}
                                    if "skills" in meta and isinstance(meta["skills"], list):
                                        allowed_skills = {str(s).strip().lower() for s in meta["skills"]}
                        except Exception:
                            pass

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

                            if allowed_skills is not None and skill_name.lower() not in allowed_skills:
                                continue

                            if cat not in categories:
                                categories[cat] = []
                            categories[cat].append(skill_name)

                    # 2. Dynamic learned skills
                    tools_dir = app.scribe.global_memory_dir / "tools"
                    if tools_dir.exists():
                        for root, _, files in os.walk(tools_dir):
                            for f in files:
                                if f.endswith(".md"):
                                    skill_name = f.replace(".md", "")
                                    if allowed_skills is not None and skill_name.lower() not in allowed_skills:
                                        continue
                                    cat = "Dynamic"
                                    if cat not in categories:
                                        categories[cat] = []
                                    categories[cat].append(skill_name)

                if categories:
                    for cat, cat_skills in sorted(categories.items()):
                        yield Static(
                            f"[{theme.ACCENT}]{cat}[/{theme.ACCENT}]  "
                            + f"[{theme.TEXT_DIM}]"
                            + ", ".join(sorted(cat_skills))
                            + f"[/{theme.TEXT_DIM}]",
                            classes="dashboard-list",
                        )
                else:
                    yield Static(
                        f"[{theme.TEXT_DIM}]No skills permanently encoded yet.[/{theme.TEXT_DIM}]",
                        classes="dashboard-list",
                    )

                yield Static(
                    f"\n[{theme.TEXT_DIM}]Type /help for commands · Shift+Enter for multiline[/{theme.TEXT_DIM}]",
                    classes="dashboard-footer",
                )

    def on_mount(self) -> None:
        self.styles.opacity = 0.0
        self.styles.animate("opacity", 1.0, duration=0.8, easing="in_out_cubic")


def create_banner_widget(width: int) -> Widget:
    """Create a responsive banner widget based on container width."""
    return DashboardWidget(terminal_width=width, id="welcome-banner", classes="banner")
