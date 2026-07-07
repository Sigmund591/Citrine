# Citrine v0.1.5
# src/core/config.py
# Version: 2
# Purpose: Singleton config loader for .citrine/config.yaml. Decoupled from KernelAdapter.
#          Auto-generates config.yaml from config.default.yaml on first run.

import shutil
import logging
import yaml
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
_CITRINE_DIR = _WORKSPACE_ROOT / ".citrine"
_CONFIG_PATH = _CITRINE_DIR / "config.yaml"
_DEFAULT_CONFIG_PATH = _CITRINE_DIR / "config.default.yaml"
_cache: dict | None = None


def _ensure_config() -> None:
    """Copy config.default.yaml → config.yaml if the user config doesn't exist yet."""
    if _CONFIG_PATH.exists():
        return
    if _DEFAULT_CONFIG_PATH.exists():
        shutil.copy2(_DEFAULT_CONFIG_PATH, _CONFIG_PATH)
        logger.info(
            "First run detected — created %s from defaults.", _CONFIG_PATH.name
        )
    else:
        logger.warning(
            "No config.yaml or config.default.yaml found in %s. "
            "Running with empty configuration.",
            _CITRINE_DIR,
        )


def _load() -> dict:
    """Load and cache the config YAML. Called once on first access."""
    global _cache
    if _cache is None:
        _ensure_config()
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                _cache = yaml.safe_load(f) or {}
        except FileNotFoundError:
            _cache = {}
    return _cache or {}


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
