# Citrine
# src/core/config.py
# Purpose: Single source of truth for application configuration, active model selection
#          (`get_active_model()`), active backend resolution (`get_active_backend()`,
#          `resolve_backend_for_model()`), context window and output limits
#          (`get_active_context_window()`, `get_active_max_output_tokens()`, `get_model_limits()`),
#          backend configurations (`get_backend_config()`, `get_backends_config()`), base URLs,
#          and reasoning parameters (`apply_model_selection()`) across TUI widgets,
#          Web sessions, probes, and turn bootstrap.

import logging
import os
import shutil
from typing import Any

import yaml

from src.core.paths import INSTALL_DIR, get_citrine_dir

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
BACKEND_DEFAULT_BASE_URLS: dict[str, str] = {
    "ollama": DEFAULT_OLLAMA_URL,
    "llamacpp": "http://127.0.0.1:8080/v1",
    "openai": "https://api.openai.com/v1",
}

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


DEFAULT_BACKEND = "ollama"
DEFAULT_CONTEXT_WINDOW = 65535
DEFAULT_MAX_OUTPUT_TOKENS = 32768


def get_active_backend(
    override_cfg: dict[str, Any] | None = None,
    model: str | None = None,
) -> str:
    """Canonical active backend resolution across all subsystems.

    Evaluation precedence:
      1. override_cfg["active_backend"]
      2. override_cfg["backend"]
      3. resolve_backend_for_model(model, override_cfg) if explicit model is provided
      4. config.get("llm.active_backend")
      5. config.get("llm.backend")
      6. resolve_backend_for_model(get_active_model(override_cfg), override_cfg)
      7. DEFAULT_BACKEND ("ollama")

    Args:
        override_cfg: Optional private LLM configuration dictionary.
        model: Optional model identifier.

    Returns:
        The canonical active backend provider name.
    """
    if override_cfg:
        val = override_cfg.get("active_backend") or override_cfg.get("backend")
        if val:
            return str(val)

    target_model = model or (get_active_model(override_cfg) if override_cfg else None)
    if target_model:
        deduced = _deduce_explicit_backend_for_model(target_model, override_cfg)
        if deduced:
            return deduced

    val = get("llm.active_backend") or get("llm.backend")
    if val:
        return str(val)

    if target_model:
        return resolve_backend_for_model(target_model, override_cfg)

    return DEFAULT_BACKEND


def get_active_context_window(override_cfg: dict[str, Any] | None = None) -> int:
    """Canonical active context window resolution across all subsystems.

    Args:
        override_cfg: Optional private LLM configuration dictionary.

    Returns:
        Context window budget in tokens.
    """
    if override_cfg:
        val = (
            override_cfg.get("llm.context_window")
            or override_cfg.get("context_window")
        )
        if val is None and isinstance(override_cfg.get("llm"), dict):
            val = override_cfg["llm"].get("context_window")
        if val is not None:
            try:
                return int(val)
            except (ValueError, TypeError):
                pass
    val = get("llm.context_window")
    if val is not None:
        try:
            return int(val)
        except (ValueError, TypeError):
            pass
    return DEFAULT_CONTEXT_WINDOW


def get_active_max_output_tokens(override_cfg: dict[str, Any] | None = None) -> int:
    """Canonical max output tokens reserve resolution across all subsystems.

    Args:
        override_cfg: Optional private LLM configuration dictionary.

    Returns:
        Max output tokens reserve limit.
    """
    if override_cfg:
        val = (
            override_cfg.get("llm.max_output_tokens")
            or override_cfg.get("max_output_tokens")
        )
        if val is None and isinstance(override_cfg.get("llm"), dict):
            val = override_cfg["llm"].get("max_output_tokens")
        if val is not None:
            try:
                return int(val)
            except (ValueError, TypeError):
                pass
    val = get("llm.max_output_tokens")
    if val is not None:
        try:
            return int(val)
        except (ValueError, TypeError):
            pass
    return DEFAULT_MAX_OUTPUT_TOKENS


def get_model_limits(override_cfg: dict[str, Any] | None = None) -> dict[str, int]:
    """Return dictionary with canonical active context_window and max_output_tokens limits.

    Args:
        override_cfg: Optional private LLM configuration dictionary.

    Returns:
        Dict containing "context_window" and "max_output_tokens" values.
    """
    return {
        "context_window": get_active_context_window(override_cfg),
        "max_output_tokens": get_active_max_output_tokens(override_cfg),
    }


def get_backends_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extract backends configuration mapping from a config dictionary or global config."""
    c = cfg if cfg is not None else raw().get("llm", {})
    if isinstance(c, dict):
        if "backends" in c and isinstance(c["backends"], dict):
            return c["backends"]
        if "llm" in c and isinstance(c["llm"], dict) and isinstance(c["llm"].get("backends"), dict):
            return c["llm"]["backends"]
    raw_llm = raw().get("llm")
    if isinstance(raw_llm, dict) and isinstance(raw_llm.get("backends"), dict):
        return raw_llm["backends"]
    return {}


def _deduce_explicit_backend_for_model(
    model_name: str, override_cfg: dict | None = None
) -> str | None:
    """Return an explicitly matched backend for `model_name`, or None if unrecognized."""
    if not model_name:
        return None

    backends_cfg = get_backends_config(override_cfg)
    for b_name, b_info in backends_cfg.items():
        if isinstance(b_info, dict) and model_name in b_info.get("models", []):
            return b_name

    name = model_name.lower()
    if name.startswith("openrouter/"):
        return "openrouter"
    if name.startswith(("ollama/", "ollama_chat/")):
        return "ollama"
    if name.startswith("gemini/"):
        return "gemini"

    try:
        from src.core.openrouter_models import find_openrouter_model

        if find_openrouter_model(model_name):
            return "openrouter"
    except Exception as e:  # noqa: BLE001
        logger.debug("OpenRouter model resolution skipped: %s", e)

    # OpenRouter model IDs natively use vendor/model slugs (e.g. anthropic/claude-sonnet-4.5,
    # openai/gpt-4o, google/gemini-2.5-pro), whereas direct native APIs use bare model names.
    if "/" in name:
        return "openrouter"

    if name.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai"
    if name.startswith("claude"):
        return "anthropic"
    if name.startswith("gemini"):
        return "gemini"
    return None


def resolve_backend_for_model(model_name: str, override_cfg: dict | None = None) -> str:
    """Deduce backend provider ('ollama', 'openai', 'gemini', 'anthropic', etc.) from model name or config."""
    deduced = _deduce_explicit_backend_for_model(model_name, override_cfg)
    if deduced:
        return deduced
    return str(
        get("llm.active_backend")
        or get("llm.backend")
        or DEFAULT_BACKEND
    )


def is_reasoning_disabled(effort: str | None) -> bool:
    """Return True if effort represents an explicitly disabled reasoning state."""
    if not effort:
        return False
    return effort.strip().lower() in ("none", "off", "disabled", "false")


def normalize_reasoning_effort(effort: str | None) -> str | None:
    """Normalize a reasoning effort string to a canonical effort or 'none'."""
    if not effort:
        return None
    val = effort.strip().lower()
    if val in ("none", "off", "disabled", "false"):
        return "none"
    return val


def get_backend_config(llm_cfg: dict[str, Any] | None, backend: str) -> dict[str, Any]:
    """Retrieve backend configuration dictionary for a given backend name."""
    backends = get_backends_config(llm_cfg)
    b = backends.get(backend, {})
    return b if isinstance(b, dict) else {}


def resolve_backend_base_url(backend: str, llm_cfg: dict[str, Any] | None = None) -> str:
    """Resolve base URL for a backend from config or defaults."""
    cfg = llm_cfg if llm_cfg is not None else raw().get("llm", {})
    custom = cfg.get("custom_base_url") if isinstance(cfg, dict) else None
    if custom:
        return str(custom)
    b_cfg = get_backend_config(cfg, backend)
    return str(b_cfg.get("base_url") or BACKEND_DEFAULT_BASE_URLS.get(backend, DEFAULT_OLLAMA_URL))


def resolve_backend_api_key(backend: str, llm_cfg: dict[str, Any] | None = None) -> str | None:
    """Resolve API key for a backend from config or environment variable."""
    b_cfg = get_backend_config(llm_cfg, backend)
    cfg_key = b_cfg.get("api_key")
    if cfg_key:
        return str(cfg_key)
    env_vars = {
        "openrouter": "OPENROUTER_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "google": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }
    env_var = env_vars.get(backend)
    if env_var:
        return os.environ.get(env_var)
    return None


def apply_model_selection(
    llm_cfg: dict[str, Any],
    model: str,
    backend: str | None = None,
    reasoning_effort: str | None = None,
    reasoning_tokens: int | None = None,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """Pure service function to apply model, backend, and reasoning parameters to an LLM config dict.

    Normalizes reasoning effort, derives enable_model_thinking, prevents stale
    reasoning carry-over across model changes, synchronizes backend selection, and
    sets context window / max output token limits.

    Args:
        llm_cfg: The LLM configuration dict (e.g. session.llm.config or config.raw()["llm"]).
        model: Target model name.
        backend: Optional backend name. If None, resolved via resolve_backend_for_model.
        reasoning_effort: Optional reasoning effort ("low", "medium", "high", "max", "none", "off").
        reasoning_tokens: Optional reasoning token budget.
        context_window: Optional context window token limit.
        max_output_tokens: Optional max output tokens token limit.

    Returns:
        The updated llm_cfg dictionary.
    """
    model_changed = llm_cfg.get("citrine_model") != model
    llm_cfg["citrine_model"] = model

    if not backend:
        backend = resolve_backend_for_model(model, llm_cfg)

    if backend:
        llm_cfg["backend"] = backend
        llm_cfg["active_backend"] = backend

    # Reasoning state management
    om = None
    try:
        from src.core.openrouter_models import find_openrouter_model

        om = find_openrouter_model(model)
    except Exception:  # noqa: BLE001
        om = None

    if reasoning_effort is not None:
        norm_effort = normalize_reasoning_effort(reasoning_effort)
        if om and om.reasoning and om.reasoning.mandatory and is_reasoning_disabled(norm_effort):
            logger.debug("Reasoning is mandatory for %s; disabling ignored.", model)
            fallback_effort = (
                om.reasoning.default_effort
                or om.reasoning.get_lowest_effort()
                or "medium"
            )
            llm_cfg["reasoning_effort"] = fallback_effort
            llm_cfg["enable_model_thinking"] = True
        else:
            llm_cfg["reasoning_effort"] = norm_effort
            llm_cfg["enable_model_thinking"] = not is_reasoning_disabled(norm_effort)
    elif model_changed:
        # Reset stale reasoning parameters when switching models without explicit effort
        if om and om.reasoning:
            default_eff = om.reasoning.default_effort
            if not default_eff and om.reasoning.supported_efforts:
                default_eff = om.reasoning.get_lowest_effort()
            llm_cfg["reasoning_effort"] = default_eff
            llm_cfg["enable_model_thinking"] = (
                om.reasoning.default_enabled
                if om.reasoning.default_enabled is not None
                else (om.reasoning.mandatory or bool(om.reasoning.supported_efforts))
            )
        else:
            llm_cfg.pop("reasoning_effort", None)
            llm_cfg["enable_model_thinking"] = True

    if reasoning_tokens is not None:
        llm_cfg["reasoning_tokens"] = reasoning_tokens
    elif model_changed:
        llm_cfg.pop("reasoning_tokens", None)

    if context_window is not None:
        llm_cfg["context_window"] = context_window
    elif model_changed:
        if om and om.context_length:
            llm_cfg["context_window"] = om.context_length
        else:
            llm_cfg.pop("context_window", None)

    if max_output_tokens is not None:
        llm_cfg["max_output_tokens"] = max_output_tokens
    elif model_changed:
        llm_cfg.pop("max_output_tokens", None)

    return llm_cfg
