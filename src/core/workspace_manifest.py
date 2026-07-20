# Citrine v0.2.0
# src/core/workspace_manifest.py
# Version: 1
# Purpose: Single reader for .citrine/workspace.yaml — the per-workspace
#          capability manifest that declares skills, MCP servers, and tool policies.
#
# Owns:
#   - Parsing and validating workspace.yaml (and legacy skills.yaml fallback)
#   - Typed accessors: skills, mcp_servers, tool_policy
#   - Graceful degradation on missing/malformed files
#
# Does NOT own:
#   - Tool registration/dispatch (tool_executor.py)
#   - Skill file loading/unlocking (search_ops.py)
#   - Global config (config.py)

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ToolPolicy:
    """Per-workspace tool allow/deny policy.

    mode:
        "default" — no workspace override, use DEFAULT_UNLOCKED_TOOLS as-is.
        "allow"   — only these tools are initially unlocked (final_answer always included).
        "deny"    — remove these tools from DEFAULT_UNLOCKED_TOOLS.
    """
    mode: str = "default"
    names: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class WorkspaceManifest:
    """Parsed .citrine/workspace.yaml contents."""

    skills: list[dict[str, Any]] = field(default_factory=list)
    mcp_servers: list[dict[str, Any]] = field(default_factory=list)
    tool_policy: ToolPolicy = field(default_factory=ToolPolicy)


# Sentinel for "not yet loaded"
_EMPTY = WorkspaceManifest()

# ---------------------------------------------------------------------------
# Cache (keyed by resolved workspace root)
# ---------------------------------------------------------------------------
_cache: dict[Path, WorkspaceManifest] = {}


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
        return ToolPolicy(mode="allow", names=frozenset(allow))

    if deny:
        if not isinstance(deny, list):
            logger.warning("workspace.yaml: 'tools.deny' must be a list. Ignoring.")
            return ToolPolicy()
        return ToolPolicy(mode="deny", names=frozenset(deny))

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


def load(workspace_root: Path) -> WorkspaceManifest:
    """Load the workspace manifest, with caching.

    Resolution order:
        1. .citrine/workspace.yaml  (preferred)
        2. .citrine/skills.yaml     (legacy fallback — skills only)
        3. Empty manifest           (all defaults)
    """
    resolved = workspace_root.resolve()
    if resolved in _cache:
        return _cache[resolved]

    manifest = _load_uncached(resolved)
    _cache[resolved] = manifest
    return manifest


def _load_uncached(workspace_root: Path) -> WorkspaceManifest:
    """Load without caching."""
    ws_path = workspace_root / ".citrine" / "workspace.yaml"
    legacy_path = workspace_root / ".citrine" / "skills.yaml"

    # Preferred: workspace.yaml
    if ws_path.exists():
        try:
            raw = ws_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw) or {}
        except Exception as e:
            logger.error("Failed to parse workspace.yaml: %s", e)
            return _EMPTY
        return _parse_manifest(data, "workspace.yaml")

    # Legacy fallback: skills.yaml → skills-only manifest
    if legacy_path.exists():
        logger.info(
            "No workspace.yaml found — falling back to legacy skills.yaml. "
            "Consider migrating to .citrine/workspace.yaml."
        )
        try:
            raw = legacy_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw) or {}
        except Exception as e:
            logger.error("Failed to parse skills.yaml: %s", e)
            return _EMPTY
        skills = data.get("skills", [])
        if not isinstance(skills, list):
            logger.warning("skills.yaml: 'skills' must be a list. Ignoring.")
            skills = []
        return WorkspaceManifest(skills=skills)

    return _EMPTY


def reload(workspace_root: Path) -> WorkspaceManifest:
    """Force-reload the manifest from disk (e.g., after user edits)."""
    resolved = workspace_root.resolve()
    _cache.pop(resolved, None)
    return load(workspace_root)


def clear_cache() -> None:
    """Clear all cached manifests (useful for tests)."""
    _cache.clear()
