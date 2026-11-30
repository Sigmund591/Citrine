# Citrine
# src/core/openrouter_models.py
# Purpose: Single source of truth for OpenRouter model discovery and reasoning metadata.
#          `fetch_openrouter_models()`, `find_openrouter_model()`, `load_cached_openrouter_models()`,
#          and `get_default_openrouter_models()` are the sole authorities for fetching, caching
#          (24h TTL in `.citrine/cache/`), extracting reasoning specifications (`OpenRouterReasoningSpec`),
#          and default fallback catalog models for OpenRouter.

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from src.core import config as citrine_config
from src.core.paths import WORKSPACE_ROOT, get_cache_dir

logger = logging.getLogger(__name__)

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
CACHE_TTL_SECONDS = 86400.0  # 24 hours


class OpenRouterReasoningSpec(BaseModel):
    """Reasoning and thinking parameter capabilities for an OpenRouter model."""

    supported: bool = True
    mandatory: bool = False
    supported_efforts: list[str] = Field(default_factory=list)
    default_effort: str | None = None
    default_enabled: bool | None = None

    def get_lowest_effort(self) -> str | None:
        """Return the lowest available reasoning effort for this model."""
        if not self.supported_efforts:
            return self.default_effort or "low"
        effort_rank = {"minimal": 1, "low": 2, "medium": 3, "high": 4, "max": 5}
        sorted_efforts = sorted(
            self.supported_efforts,
            key=lambda e: effort_rank.get(e.lower(), 99),
        )
        return sorted_efforts[0]


class OpenRouterModel(BaseModel):
    """Metadata schema for a model provided via OpenRouter."""

    id: str
    name: str
    context_length: int = 4096
    supported_parameters: list[str] = Field(default_factory=list)
    reasoning: OpenRouterReasoningSpec | None = None
    pricing: dict[str, Any] = Field(default_factory=dict)
    description: str = ""
    supports_tools: bool = False


# In-memory singleton cache to prevent redundant disk I/O within the same process
_MEM_CACHE: list[OpenRouterModel] | None = None
_MEM_CACHE_TIME: float = 0.0
_MEM_CACHE_MTIME: float = 0.0


def _get_cache_file() -> Path:
    """Return canonical path to OpenRouter model cache file."""
    cache_dir = get_cache_dir(WORKSPACE_ROOT)
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / "openrouter_models.json"


def _parse_model_entry(item: dict[str, Any]) -> OpenRouterModel | None:
    """Safely parse a single raw OpenRouter API entry into an OpenRouterModel."""
    model_id = item.get("id")
    if not model_id or not isinstance(model_id, str):
        return None

    name = item.get("name") or model_id
    context_length = int(item.get("context_length") or 4096)
    supported_parameters = [
        p for p in item.get("supported_parameters", []) if isinstance(p, str)
    ]
    supports_tools = "tools" in supported_parameters

    raw_reasoning = item.get("reasoning")
    reasoning_spec: OpenRouterReasoningSpec | None = None
    if isinstance(raw_reasoning, dict):
        efforts = raw_reasoning.get("supported_efforts") or []
        reasoning_spec = OpenRouterReasoningSpec(
            mandatory=bool(raw_reasoning.get("mandatory", False)),
            supported_efforts=[e for e in efforts if isinstance(e, str)],
            default_effort=raw_reasoning.get("default_effort"),
            default_enabled=raw_reasoning.get("default_enabled"),
        )
    elif "reasoning" in supported_parameters or "include_reasoning" in supported_parameters:
        reasoning_spec = OpenRouterReasoningSpec(
            mandatory=False,
            supported_efforts=[],
            default_effort=None,
            default_enabled=None,
        )

    raw_pricing = item.get("pricing")
    return OpenRouterModel(
        id=model_id,
        name=name,
        context_length=context_length,
        supported_parameters=supported_parameters,
        reasoning=reasoning_spec,
        pricing=raw_pricing if isinstance(raw_pricing, dict) else {},
        description=str(item.get("description", "")),
        supports_tools=supports_tools,
    )


def load_cached_openrouter_models(allow_expired: bool = False) -> list[OpenRouterModel]:
    """Synchronously load OpenRouter models from in-memory cache or disk file.

    Args:
        allow_expired: When True, returns cached models even if older than CACHE_TTL_SECONDS.

    Returns:
        List of cached OpenRouterModel instances, or empty list if unavailable or expired.
    """
    global _MEM_CACHE, _MEM_CACHE_TIME, _MEM_CACHE_MTIME

    now = time.time()
    if _MEM_CACHE is not None and (now - _MEM_CACHE_TIME) < CACHE_TTL_SECONDS:
        return _MEM_CACHE

    cache_file = _get_cache_file()
    if not cache_file.exists():
        return []

    try:
        current_mtime = cache_file.stat().st_mtime
    except OSError:
        current_mtime = 0.0

    if _MEM_CACHE is not None and current_mtime > 0.0 and current_mtime == _MEM_CACHE_MTIME:
        return _MEM_CACHE if allow_expired else []

    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        saved_at = float(data.get("saved_at", 0.0))
        models_data = data.get("models", [])
        parsed: list[OpenRouterModel] = []
        for item in models_data:
            if isinstance(item, dict):
                try:
                    parsed.append(OpenRouterModel.model_validate(item))
                except Exception as err:  # noqa: BLE001
                    logger.debug("Skipping unparseable cached model: %s", err)
                    continue
        if parsed:
            _MEM_CACHE = parsed
            _MEM_CACHE_TIME = saved_at
            _MEM_CACHE_MTIME = current_mtime
            if allow_expired or (now - saved_at) < CACHE_TTL_SECONDS:
                return parsed
    except Exception as e:  # noqa: BLE001
        logger.debug("Failed to read OpenRouter model cache: %s", e)

    return []


def _save_openrouter_cache(models: list[OpenRouterModel]) -> None:
    """Atomically persist models to disk cache."""
    global _MEM_CACHE, _MEM_CACHE_TIME, _MEM_CACHE_MTIME

    cache_file = _get_cache_file()
    tmp_file = cache_file.with_suffix(".tmp")
    now = time.time()
    payload = {
        "saved_at": now,
        "count": len(models),
        "models": [m.model_dump() for m in models],
    }

    try:
        tmp_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_file.replace(cache_file)
        _MEM_CACHE = models
        _MEM_CACHE_TIME = now
        try:
            _MEM_CACHE_MTIME = cache_file.stat().st_mtime
        except OSError:
            _MEM_CACHE_MTIME = 0.0
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not persist OpenRouter models cache to %s: %s", cache_file, e)
        if tmp_file.exists():
            tmp_file.unlink(missing_ok=True)


async def fetch_openrouter_models(force: bool = False, timeout: float = 6.0) -> list[OpenRouterModel]:
    """Fetch OpenRouter models catalog from API or valid cache.

    Args:
        force: When True, bypasses cache and forces network fetch.
        timeout: Network timeout in seconds for the HTTP request.

    Returns:
        List of OpenRouterModel instances.
    """
    if not force:
        cached = load_cached_openrouter_models()
        if cached:
            return cached

    # Resolve API Key if available
    api_key = citrine_config.resolve_backend_api_key("openrouter")
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(OPENROUTER_MODELS_URL, headers=headers)
            if resp.status_code == 200:
                body = resp.json()
                raw_models = body.get("data", [])
                parsed_models: list[OpenRouterModel] = []
                for raw in raw_models:
                    if isinstance(raw, dict):
                        m = _parse_model_entry(raw)
                        if m:
                            parsed_models.append(m)

                if parsed_models:
                    _save_openrouter_cache(parsed_models)
                    return parsed_models
            else:
                logger.warning(
                    "OpenRouter API models endpoint returned status %d", resp.status_code
                )
    except Exception as e:  # noqa: BLE001
        logger.debug("Failed to fetch models from OpenRouter: %s", e)

    # Fallback to expired cache if available
    fallback_cached = load_cached_openrouter_models(allow_expired=True)
    if fallback_cached:
        return fallback_cached

    # Ultimate fallback: configured default models in config.yaml or built-in defaults
    return get_default_openrouter_models()


def get_default_openrouter_models() -> list[OpenRouterModel]:
    """Return default fallback OpenRouter models when cache or API is unavailable."""
    default_openrouter_models = citrine_config.get(
        "llm.backends.openrouter.models"
    ) or [
        "z-ai/glm-5.3-flash",
        "deepseek/deepseek-v4-flash-0731",
        "minimax/minimax-m2.7",
        "google/gemini-3.8-flash",
        "openai/gpt-oss-120b",
        "anthropic/claude-sonnet-4.5",
    ]
    return [
        OpenRouterModel(
            id=mid,
            name=mid,
            context_length=65535,
            supported_parameters=["tools", "reasoning"],
            reasoning=OpenRouterReasoningSpec(mandatory=False),
            supports_tools=True,
        )
        for mid in default_openrouter_models
        if isinstance(mid, str)
    ]


def find_openrouter_model(model_id: str) -> OpenRouterModel | None:
    """Find a specific model in the OpenRouter models catalog."""
    norm = model_id.removeprefix("openrouter/").strip().lower().removesuffix(":latest")
    models = load_cached_openrouter_models()
    if not models:
        models = get_default_openrouter_models()
    for m in models:
        if m.id.lower().removesuffix(":latest") == norm:
            return m
    return None
