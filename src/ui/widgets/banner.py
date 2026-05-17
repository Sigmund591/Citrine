# Citrine v0.0.1
# src/ui/widgets/banner.py
# Version: 1
# Purpose: Beautiful welcome banner widget for Citrine.

from textual.widgets import Static
from rich.text import Text
from rich.panel import Panel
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

def create_banner_widget(width: int) -> Static:
    """Create a responsive banner widget based on container width."""
    banner = Text.from_markup(
        f"[{theme.AMBER}]{WELCOME_HEADER}[/{theme.AMBER}]\n"
        f"[bold {theme.GREEN}]v0.0.1 Online — streaming enabled[/bold {theme.GREEN}]\n\n"
        f"[{theme.DIM}]Unified Cognitive Shell — Textual TUI. "
        f"Type /help for commands.[/{theme.DIM}]"
    )
    return Static(Panel(banner, border_style=theme.AMBER), id="welcome-banner", classes="banner")
