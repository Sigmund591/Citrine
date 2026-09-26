# Citrine v0.5.0
# src/ui/controllers/command_controller.py
# Purpose: All slash-command handlers extracted from CitrineOS.
#          Each method mirrors the _cmd_* signature so COMMAND_REGISTRY
#          handler_method strings need only update the prefix.
#
#          Keep these thin where possible — push real logic into dedicated
#          modules (checkpoint, scribe, workspace_manifest, tool_executor).

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.table import Table

from src.core import workspace_manifest
from src.core.checkpoint import checkpoint_mgr
from src.core.commands import COMMAND_REGISTRY
from src.ui import theme

if TYPE_CHECKING:
    from main import CitrineOS

logger = logging.getLogger("citrine.commands")


class CommandController:
    """Handles all slash-command routing. Lives on CitrineOS so the
    COMMAND_REGISTRY handler_method strings can point here."""

    def __init__(self, app: CitrineOS):
        self.app = app
        self._commands: dict[str, tuple[str, Any]] = {}
        for cmd in COMMAND_REGISTRY:
            handler = getattr(self, cmd.handler_method, None)
            self._commands[f"/{cmd.name}"] = (cmd.description, handler)
            for alias in cmd.aliases:
                self._commands[f"/{alias}"] = (f"Alias for /{cmd.name}", handler)

    @property
    def commands(self) -> dict[str, tuple[str, Any]]:
        return self._commands

    def dispatch(self, raw: str) -> bool:
        """Returns True if `raw` was handled as a slash command."""
        if not raw.startswith("/"):
            return False
        parts = raw.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        meta = self._commands.get(cmd)
        if not meta:
            self.app.warn(f"Unknown command: {cmd}. Type /help to see available commands.")
            return True
        _desc, handler = meta
        if handler:
            try:
                handler(arg)
            except Exception as e:
                self.app.error(f"Command failed: {e}")
        return True

    def get_matches(self, prefix: str) -> list[tuple[str, str]]:
        """Return [(command, description)] for commands matching prefix."""
        p = prefix.lower()
        return [
            (cmd, desc)
            for cmd, (desc, _) in self._commands.items()
            if cmd.startswith(p)
        ]

    # ── Info commands ───────────────────────────────────────────────────────────

    def _cmd_help(self, _arg: str) -> None:
        """Show the slash-command table."""
        app = self.app

        table = Table(box=None)
        table.add_column("Command", style=f"bold {theme.ACCENT}")
        table.add_column("Aliases", style=theme.TEXT_DIM)
        table.add_column("Description", style=theme.TEXT)
        for cmd in COMMAND_REGISTRY:
            aliases = ", ".join(f"/{a}" for a in cmd.aliases) if cmd.aliases else "\u2014"
            table.add_row(f"/{cmd.name}", aliases, cmd.description)
        app.print_static_message(table)

    # ── UI gesture stubs ──────────────────────────────────────────────────────

    def _cmd_clear(self, _arg: str) -> None:
        self.app.action_clear_chat()

    def _cmd_home(self, _arg: str) -> None:
        self.app.action_home()

    def _cmd_copy(self, _arg: str) -> None:
        self.app.action_copy_last()

    def _cmd_sidebar(self, _arg: str) -> None:
        self.app.action_toggle_sidebar()

    # ── Mode switches ──────────────────────────────────────────────────────────

    def _cmd_agent(self, _arg: str) -> None:
        self.app._active_mode = "agent"
        self.app.info("Mode: Agent — full agentic execution with tools.")

    def _cmd_plan(self, _arg: str) -> None:
        self.app._active_mode = "plan"
        self.app.info("Mode: Planning — produce a structured plan before acting.")

    def _cmd_chat(self, _arg: str) -> None:
        self.app._active_mode = "chat"
        self.app.info("Mode: Conversational — direct response, no tools.")

    # ── Skill activation ───────────────────────────────────────────────────────

    def _cmd_skill(self, arg: str) -> None:
        """Switch active skill: look up manifest, unlock tools, update panel."""
        app = self.app
        skill = arg.strip()
        if not skill:
            app.warn("Usage: /skill <name>  (e.g. /skill agent)")
            return

        skill_clean = skill.removesuffix(".md")
        skill_name = f"{skill_clean}.md"

        if app._panel:
            app._panel.skill = skill_name

        from src.core.paths import INSTALL_DIR as CITRINE_INSTALL_DIR
        from src.tools.tool_executor import registry as tool_registry

        workspace_root = app.workspace_mgr.root if hasattr(app, "workspace_mgr") and app.workspace_mgr else Path.cwd().resolve()
        manifest = workspace_manifest.load(workspace_root)
        entry = next(
            (
                s
                for s in manifest.skills
                if str(s.get("name", "")).lower() == skill_clean.lower()
            ),
            None,
        )

        if entry and entry.get("path"):
            skill_file = workspace_root / ".citrine" / "skills" / entry["path"]
            if not skill_file.exists():
                skill_file = CITRINE_INSTALL_DIR / "skills" / entry["path"]
            if skill_file.exists():
                content = skill_file.read_text(encoding="utf-8")
                tools_list = workspace_manifest.parse_skill_allowed_tools(content)
                if tools_list:
                    for t_name in tools_list:
                        tool_registry.unlock_tool(t_name)
                    app.info(
                        f"Active skill switched to {skill_name} ({len(tools_list)} tools unlocked)"
                    )
                    return

        app.info(f"Active skill set to {skill_name}")

    # ── Session lifecycle ──────────────────────────────────────────────────────

    def _cmd_consolidate(self, _arg: str) -> None:
        """Rebuild the MEMORY.md index from memory staging folders."""
        app = self.app
        try:
            if app.scribe is not None:
                app.scribe.rebuild_index()
                app.info("Memory index (MEMORY.md) consolidated.")
            else:
                app.warn("Memory scribe unavailable.")
        except Exception as e:
            logger.error("Failed to consolidate memory index: %s", e)
            app.error(f"Consolidation failed: {e}")

    def _cmd_undo(self, arg: str) -> None:
        """Rollback the most recent turn and restore workspace state."""
        app = self.app
        if not app.session_id:
            app.warn("No active session to undo.")
            return

        # Resolve target turn
        target = app.turn_count
        if app.session_log.events:
            target = max((e.turn for e in app.session_log.events), default=1)
        if arg.strip().isdigit():
            target = int(arg.strip())

        # Checkpoint rollback
        workspace_root = app.tool_executor.workspace_root if getattr(app, "tool_executor", None) else Path.cwd().resolve()
        reverted = checkpoint_mgr.rollback_to_checkpoint(
            workspace_root, app.session_id, target
        )

        # Prune session log events
        app.session_log.events = [
            e for e in app.session_log.events if getattr(e, "turn", 1) < target
        ]
        app.turn_count = max(1, target - 1)
        if app._panel:
            app._panel.turn_count = app.turn_count

        # Prune turn folders on disk
        if app.scribe and app.scribe.turns_dir.exists():
            for t_dir in sorted(app.scribe.turns_dir.glob("turn_*")):
                ch_file = t_dir / "chat_history.json"
                if ch_file.exists():
                    try:
                        from src.agents.session_log import SessionLog

                        s_log = SessionLog.from_disk(ch_file)
                        max_t = max((e.turn for e in s_log.events), default=0)
                        if max_t >= target:
                            shutil.rmtree(t_dir, ignore_errors=True)
                    except Exception as e:
                        logger.warning(
                            "Error inspecting turn dir %s during undo: %s", t_dir, e
                        )

        app.info(f"Rolled back turn {target} ({len(reverted)} files reverted).")

    def _cmd_exit(self, _arg: str) -> None:
        app = self.app
        if app._agent_busy and app._active_worker and not app._active_worker.is_cancelled:
            app.action_abort()
        app.exit()
