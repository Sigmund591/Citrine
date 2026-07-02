# Citrine v0.1.0
# src/core/config.py
# Version: 1
# Purpose: Singleton config loader for .citrine/config.yaml. Decoupled from KernelAdapter.

import yaml
from pathlib import Path
from typing import Any

_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _WORKSPACE_ROOT / ".citrine" / "config.yaml"
_cache: dict | None = None


def _load() -> dict:
    """Load and cache the config YAML. Called once on first access."""
    global _cache
    if _cache is None:
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                _cache = yaml.safe_load(f) or {}
        except FileNotFoundError:
            _cache = {}
    return _cache


def get(dotpath: str, default: Any = None) -> Any:
    """
    Get a config value by dot-separated key path.

    Examples:
        config.get("agent.max_thinking_chars", 8000)
        config.get("memory.semantic.indexed_extensions", [".py", ".md"])
        config.get("tts.samplerate", 24000)
    """
    cfg = _load()
    keys = dotpath.split(".")
    for k in keys:
        if isinstance(cfg, dict):
            cfg = cfg.get(k)
        else:
            return default
        if cfg is None:
            return default
    return cfg


def raw() -> dict:
    """Return the full raw config dict (for modules that need bulk access)."""
    return _load()


def reload() -> dict:
    """Force-reload config from disk (e.g. after user edits config.yaml)."""
    global _cache
    _cache = None
    return _load()
