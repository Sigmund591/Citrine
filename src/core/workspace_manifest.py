# Citrine
# src/core/workspace_manifest.py
# Purpose: Single source of truth for skill file resolution, markdown YAML frontmatter splitting
#          (`split_yaml_frontmatter()`), and workspace capability declarations.
#          Sole resolver for skill file paths (`resolve_skill_file()`), `SKILL.md` frontmatter tool
#          policy parsing (`parse_skill_allowed_tools()`), and declared allowed tools (`get_skill_allowed_tools()`).

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from src.core.paths import get_citrine_dir, get_workspace_manifest_path

logger = logging.getLogger(__name__)

_RE_YAML_FRONTMATTER = re.compile(
    r"\A(?:\ufeff)?(?:[ \t]*\r?\n)*---[ \t]*\r?\n(.*?\r?\n)?---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)


def split_yaml_frontmatter(content: str) -> tuple[str | None, str]:
    """Split a markdown document into `(frontmatter_yaml, body)` using line-anchored `---` fences.

    Returns `(None, content)` when no valid opening and closing `---` delimiter lines exist.
    """
    match = _RE_YAML_FRONTMATTER.match(content)
    if not match:
        return None, content
    return match.group(1) or "", content[match.end() :]


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ToolPolicy:
    """Per-workspace tool allow/deny policy.

    mode:
        "default" — no workspace override, use DEFAULT_UNLOCKED_TOOLS as-is.
        "allow"   — only these tools are initially unlocked (final_answer always included).
        "deny"    — remove these tools from DEFAULT_UNLOCKED_TOOLS.
    """
    mode: str = "default"
    names: set[str] | frozenset[str] = field(default_factory=set)


@dataclass
class WorkspaceManifest:
    """Parsed .citrine/workspace.yaml contents."""

    skills: list[dict[str, Any]] = field(default_factory=list)
    mcp_servers: list[dict[str, Any]] = field(default_factory=list)
    tool_policy: ToolPolicy = field(default_factory=ToolPolicy)


def _parse_tool_policy(raw: dict[str, Any] | None) -> ToolPolicy:
    """Parse the optional `tools:` section into a ToolPolicy."""
    if not raw or not isinstance(raw, dict):
        return ToolPolicy()

    allow = raw.get("allow")
    deny = raw.get("deny")

    if allow and deny:
        logger.warning(
            "workspace.yaml: both 'tools.allow' and 'tools.deny' are set — "
            "this is invalid. Falling back to defaults."
        )
        return ToolPolicy()

    if allow:
        if not isinstance(allow, list):
            logger.warning("workspace.yaml: 'tools.allow' must be a list. Ignoring.")
            return ToolPolicy()
        return ToolPolicy(mode="allow", names=set(allow))

    if deny:
        if not isinstance(deny, list):
            logger.warning("workspace.yaml: 'tools.deny' must be a list. Ignoring.")
            return ToolPolicy()
        return ToolPolicy(mode="deny", names=set(deny))

    return ToolPolicy()


def _parse_manifest(data: dict[str, Any], source: str) -> WorkspaceManifest:
    """Build a WorkspaceManifest from parsed YAML data."""
    # Skills
    skills_raw = data.get("skills")
    if skills_raw is None:
        skills = []
    elif not isinstance(skills_raw, list):
        logger.warning("%s: 'skills' must be a list. Ignoring.", source)
        skills = []
    else:
        skills = skills_raw

    # MCP servers
    mcp_raw = data.get("mcp")
    if mcp_raw is None:
        mcp_servers = []
    elif not isinstance(mcp_raw, list):
        logger.warning("%s: 'mcp' must be a list. Ignoring.", source)
        mcp_servers = []
    else:
        mcp_servers = mcp_raw

    # Tool policy
    tool_policy = _parse_tool_policy(data.get("tools"))

    return WorkspaceManifest(
        skills=skills,
        mcp_servers=mcp_servers,
        tool_policy=tool_policy,
    )


def _parse_skill_frontmatter(content: str) -> dict[str, Any]:
    """Parse a SKILL.md file's YAML frontmatter block (the `---`-delimited
    header at the top of the file), returning {} if there is none or it
    fails to parse."""
    frontmatter_raw, _ = split_yaml_frontmatter(content)
    if frontmatter_raw is None:
        return {}
    try:
        data = yaml.safe_load(frontmatter_raw)
    except yaml.YAMLError as e:
        logger.warning("Failed to parse SKILL.md frontmatter: %s", e)
        return {}
    return data if isinstance(data, dict) else {}


def parse_skill_allowed_tools(content: str) -> list[str]:
    """Extract the `allowed-tools` list from a SKILL.md's YAML frontmatter.

    Single validation pathway for this field — both the agent-driven
    `load_skill` tool and the user-driven `/skill` slash command call this
    instead of each scraping the raw markdown with their own regex, so they
    agree on what a skill's frontmatter means.
    """
    meta = _parse_skill_frontmatter(content)
    raw = meta.get("allowed-tools")
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    return re.findall(r"[\w_-]+", str(raw))


def resolve_skill_file(
    entry: dict[str, Any] | str, workspace_root: Path, install_dir: Path
) -> Path | None:
    """Canonical skill file resolver across skill_ops, command_controller, probes, etc.

    Checks candidates in order (confined to workspace_root or install_dir):
      1. Absolute path if given
      2. workspace_root / ".citrine" / "skills" / rel_path
      3. workspace_root / rel_path
      4. install_dir / "skills" / rel_path
      5. install_dir / rel_path
    """
    rel_path = entry.get("path") if isinstance(entry, dict) else entry
    if not rel_path:
        return None

    ws_resolved = workspace_root.resolve()
    inst_resolved = install_dir.resolve()

    def _resolve_confined_file(candidate: Path) -> Path | None:
        try:
            if not candidate.exists() or candidate.is_dir():
                return None
            resolved = candidate.resolve()
            if resolved.is_dir():
                return None
            if resolved.is_relative_to(ws_resolved) or resolved.is_relative_to(inst_resolved):
                return resolved
        except OSError:
            return None
        return None

    p = Path(rel_path)
    if p.is_absolute():
        return _resolve_confined_file(p)

    candidates = [
        get_citrine_dir(workspace_root) / "skills" / rel_path,
        workspace_root / rel_path,
        install_dir / "skills" / rel_path,
        install_dir / rel_path,
    ]
    for candidate in candidates:
        resolved = _resolve_confined_file(candidate)
        if resolved is not None:
            return resolved
    return None


def load(workspace_root: Path) -> WorkspaceManifest:
    """Load the workspace manifest directly from disk.

    Resolution order:
        1. .citrine/workspace.yaml  (canonical manifest)
        2. Empty manifest           (all defaults)
    """
    resolved = workspace_root.resolve()
    ws_path = get_workspace_manifest_path(resolved)

    if ws_path.exists():
        try:
            raw = ws_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw) or {}
        except Exception as e:
            logger.error("Failed to parse workspace.yaml: %s", e)
            return WorkspaceManifest()
        return _parse_manifest(data, "workspace.yaml")

    return WorkspaceManifest()


def get_skill_allowed_tools(
    skill_name: str, workspace_root: Path, install_dir: Path
) -> list[str]:
    """Resolve a skill by name from the manifest and return its declared allowed tools list.

    Canonical resolver used across slash commands, WebSession, and tool loading.
    """
    manifest = load(workspace_root)
    clean_name = skill_name.removesuffix(".md").lower()
    entry = next(
        (
            s
            for s in manifest.skills
            if str(s.get("name", "")).removesuffix(".md").lower() == clean_name
        ),
        None,
    )
    if not entry:
        return []
    skill_file = resolve_skill_file(entry, workspace_root, install_dir)
    if not skill_file or not skill_file.exists():
        return []
    try:
        content = skill_file.read_text(encoding="utf-8")
        return parse_skill_allowed_tools(content)
    except Exception as e:
        logger.debug("Could not parse allowed tools for skill %s: %s", skill_name, e)
        return []

