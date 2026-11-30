# Citrine
# tests/core/test_openrouter_models.py
# Purpose: Unit tests for OpenRouter model discovery, caching, and reasoning metadata extraction.

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.core.openrouter_models import (
    _parse_model_entry,
    fetch_openrouter_models,
    find_openrouter_model,
)


def test_parse_model_entry_with_reasoning():
    """Verify parsing of an OpenRouter model with reasoning specs."""
    raw = {
        "id": "anthropic/claude-sonnet-4.6",
        "name": "Anthropic: Claude Sonnet 4.6",
        "context_length": 200000,
        "supported_parameters": ["tools", "reasoning", "reasoning_effort"],
        "reasoning": {
            "mandatory": False,
            "supported_efforts": ["max", "high", "medium", "low"],
            "default_effort": "medium",
            "default_enabled": True,
        },
        "pricing": {"prompt": "0.000003", "completion": "0.000015"},
        "description": "Claude Sonnet 4.6 description",
    }

    model = _parse_model_entry(raw)
    assert model is not None
    assert model.id == "anthropic/claude-sonnet-4.6"
    assert model.name == "Anthropic: Claude Sonnet 4.6"
    assert model.context_length == 200000
    assert model.supports_tools is True
    assert model.reasoning is not None
    assert model.reasoning.supported is True
    assert model.reasoning.mandatory is False
    assert model.reasoning.default_effort == "medium"
    assert "high" in model.reasoning.supported_efforts


def test_parse_model_entry_mandatory_reasoning():
    """Verify parsing of mandatory reasoning models like DeepSeek R1."""
    raw = {
        "id": "deepseek/deepseek-r1",
        "name": "DeepSeek: R1",
        "context_length": 164000,
        "supported_parameters": ["tools", "include_reasoning"],
        "reasoning": {
            "mandatory": True,
        },
    }

    model = _parse_model_entry(raw)
    assert model is not None
    assert model.supports_tools is True
    assert model.reasoning is not None
    assert model.reasoning.supported is True
    assert model.reasoning.mandatory is True


def test_parse_model_entry_no_reasoning():
    """Verify parsing of models without reasoning."""
    raw = {
        "id": "meta-llama/llama-3.1-8b-instruct",
        "name": "Llama 3.1 8B",
        "context_length": 128000,
        "supported_parameters": ["tools"],
    }

    model = _parse_model_entry(raw)
    assert model is not None
    assert model.supports_tools is True
    assert model.reasoning is None


@pytest.mark.asyncio
async def test_fetch_openrouter_models_with_mocked_api(tmp_path, monkeypatch):
    """Verify fetch_openrouter_models writes cache and returns parsed models."""
    sample_api_response = {
        "data": [
            {
                "id": "test/model-reasoning",
                "name": "Test Reasoning Model",
                "context_length": 65536,
                "supported_parameters": ["tools", "reasoning"],
                "reasoning": {"mandatory": False, "supported_efforts": ["high", "low"]},
            },
            {
                "id": "test/model-basic",
                "name": "Test Basic Model",
                "context_length": 8192,
                "supported_parameters": ["tools"],
            },
        ]
    }

    from unittest.mock import MagicMock

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = sample_api_response

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = mock_resp

    monkeypatch.setattr("src.core.openrouter_models.get_cache_dir", lambda _: tmp_path)
    monkeypatch.setattr("src.core.openrouter_models.WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr("src.core.openrouter_models._MEM_CACHE", None)

    with patch("httpx.AsyncClient", return_value=mock_client):
        models = await fetch_openrouter_models(force=True)

    assert len(models) == 2
    assert models[0].id == "test/model-reasoning"
    assert models[0].supports_tools is True
    assert models[0].reasoning is not None
    assert models[0].reasoning.supported_efforts == ["high", "low"]

    # Verify cache file was written to disk
    cache_file = tmp_path / "openrouter_models.json"
    assert cache_file.exists()
    cached_content = json.loads(cache_file.read_text(encoding="utf-8"))
    assert cached_content["count"] == 2

    # Verify finding model by id
    found = find_openrouter_model("test/model-reasoning")
    assert found is not None
    assert found.id == "test/model-reasoning"


@pytest.mark.asyncio
async def test_fetch_openrouter_models_fallback_on_network_error(tmp_path, monkeypatch):
    """Verify fetch_openrouter_models falls back gracefully on network failure."""
    monkeypatch.setattr("src.core.openrouter_models.get_cache_dir", lambda _: tmp_path)
    monkeypatch.setattr("src.core.openrouter_models.WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr("src.core.openrouter_models._MEM_CACHE", None)

    with patch("httpx.AsyncClient.get", side_effect=Exception("network down")):
        models = await fetch_openrouter_models(force=True)

    assert isinstance(models, list)
    assert len(models) > 0
    # Fallback models should be tool-enabled
    assert all(m.supports_tools for m in models)


@pytest.mark.asyncio
async def test_load_cached_openrouter_models_enforces_disk_ttl(tmp_path, monkeypatch):
    """Expired disk cache returns empty by default and refreshes via API, while allow_expired=True returns fallback models."""
    import time

    from src.core.openrouter_models import (
        CACHE_TTL_SECONDS,
        load_cached_openrouter_models,
    )

    monkeypatch.setattr("src.core.openrouter_models.get_cache_dir", lambda _: tmp_path)
    monkeypatch.setattr("src.core.openrouter_models.WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr("src.core.openrouter_models._MEM_CACHE", None)
    monkeypatch.setattr("src.core.openrouter_models._MEM_CACHE_TIME", 0.0)
    monkeypatch.setattr("src.core.openrouter_models._MEM_CACHE_MTIME", 0.0)

    expired_payload = {
        "saved_at": time.time() - CACHE_TTL_SECONDS - 3600.0,
        "count": 1,
        "models": [
            {
                "id": "expired/model-v1",
                "name": "Expired Model",
                "context_length": 32768,
                "supported_parameters": ["tools"],
                "supports_tools": True,
            }
        ],
    }
    cache_file = tmp_path / "openrouter_models.json"
    cache_file.write_text(json.dumps(expired_payload), encoding="utf-8")

    # Standard load rejects expired disk cache
    assert load_cached_openrouter_models() == []

    # Fallback mode returns expired disk cache when needed
    fallback = load_cached_openrouter_models(allow_expired=True)
    assert len(fallback) == 1
    assert fallback[0].id == "expired/model-v1"

