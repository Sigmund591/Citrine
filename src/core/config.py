# Citrine
# src/core/config.py
# Purpose: Singleton config loader for .citrine/config.yaml. Decoupled from LLMAdapter.
#          Auto-generates config.yaml from config.default.yaml on first run.

import logging
import shutil
from typing import Any

import yaml

from src.core.paths import INSTALL_DIR, get_citrine_dir

logger = logging.getLogger(__name__)

_CITRINE_DIR = get_citrine_dir(INSTALL_DIR)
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
        config.get("memory.staging_dirs", ["domain", "tools"])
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


DEFAULT_MODEL = "qwen3.5_9b_citrine:latest"


def get_active_model(override_cfg: dict | None = None) -> str:
    """Canonical active model resolution across all subsystems.

    Checks:
      1. override_cfg dict if provided (e.g. llm.config)
      2. config.get("llm.citrine_model")
      3. DEFAULT_MODEL
    """
    if override_cfg:
        val = (
            override_cfg.get("llm.citrine_model")
            or override_cfg.get("citrine_model")
        )
        if val:
            return str(val)
    return str(
        get("llm.citrine_model")
        or DEFAULT_MODEL
    )


def resolve_backend_for_model(model_name: str, override_cfg: dict | None = None) -> str:
    """Deduce backend provider ('ollama', 'openai', 'anthropic', etc.) from model name or config."""
    if not model_name:
        return str(
            get("llm.active_backend")
            or "ollama"
        )

    cfg = override_cfg or raw()
    backends_cfg = None
    if "llm" in cfg and isinstance(cfg["llm"], dict):
        backends_cfg = cfg["llm"].get("backends")
    if not backends_cfg and isinstance(raw().get("llm"), dict):
        backends_cfg = raw()["llm"].get("backends")
    if not backends_cfg:
        backends_cfg = {}

    if isinstance(backends_cfg, dict):
        for b_name, b_info in backends_cfg.items():
            if isinstance(b_info, dict) and model_name in b_info.get("models", []):
                return str(b_name)

    name = model_name.lower()
    if name.startswith("openrouter/"):
        return "openrouter"

    try:
        from src.core.openrouter_models import find_openrouter_model

        if find_openrouter_model(model_name):
            return "openrouter"
    except Exception as e:  # noqa: BLE001
        logger.debug("OpenRouter model resolution skipped: %s", e)

    if name.startswith(("gpt-", "o1", "o3")):
        return "openai"
    elif name.startswith("claude"):
        return "anthropic"
    elif name.startswith("gemini"):
        return "google"
    return "ollama"
