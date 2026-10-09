# Citrine
# src/core/probes.py
# Purpose: System, hardware, memory metrics, murmurs, and model discovery probes.
#
# Owns:
#   - get_memory_metrics: line and document metrics for memory subsystem.
#   - load_murmurs: parse and cache ambient murmurs from murmurs.yaml.
#   - get_system_info: aggregated workspace, murmurs, tool, and skill discovery.
#   - get_pulled_models: local Ollama and configured inference backend model discovery.

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml

from src.core import config as citrine_config
from src.core.paths import INSTALL_DIR, WORKSPACE_ROOT, get_memory_dir, get_murmurs_path
from src.core.version import __version__

logger = logging.getLogger("citrine.core.probes")

__all__ = [
    "get_memory_metrics",
    "get_pulled_models",
    "get_system_info",
    "is_ast_available",
    "is_tui_available",
    "is_web_available",
    "load_murmurs",
]


def is_ast_available() -> bool:
    """Check if tree-sitter AST parsing dependencies are installed without importing them."""
    import importlib.util

    try:
        return importlib.util.find_spec("tree_sitter") is not None
    except (ImportError, AttributeError, ValueError):
        return False


def is_tui_available() -> bool:
    """Check if Textual UI dependencies are installed without importing them."""
    import importlib.util

    try:
        return importlib.util.find_spec("textual") is not None
    except (ImportError, AttributeError, ValueError):
        return False


def is_web_available() -> bool:
    """Check if FastAPI, Uvicorn, and WebSockets dependencies are installed without importing them."""
    import importlib.util

    try:
        return (
            importlib.util.find_spec("fastapi") is not None
            and importlib.util.find_spec("uvicorn") is not None
            and importlib.util.find_spec("websockets") is not None
        )
    except (ImportError, AttributeError, ValueError):
        return False


def get_memory_metrics(
    workspace_root: Path | None = None,
    install_dir: Path | None = None,
) -> dict[str, int]:
    """Calculate line counts and document counts from the memory subsystem."""
    root = workspace_root if workspace_root is not None else WORKSPACE_ROOT
    mem_dir = get_memory_dir(root)
    index_lines = 0
    user_lines = 0
    docs_count = 0

    idx_file = mem_dir / "MEMORY.md"
    if idx_file.exists():
        try:
            with open(idx_file, "r", encoding="utf-8") as f:
                index_lines = sum(1 for _ in f)
        except (OSError, UnicodeDecodeError):
            pass

    user_file = mem_dir / "USER.md"
    if not user_file.exists() and install_dir is not None:
        user_file = get_memory_dir(install_dir) / "USER.md"
    if user_file.exists():
        try:
            with open(user_file, "r", encoding="utf-8") as f:
                user_lines = sum(1 for _ in f)
        except (OSError, UnicodeDecodeError):
            pass

    domain_dir = mem_dir / "domain"
    if domain_dir.exists():
        docs_count += len(list(domain_dir.glob("*.md")))

    tools_dir = mem_dir / "tools"
    if tools_dir.exists():
        docs_count += len(list(tools_dir.glob("*.md")))

    return {
        "index_lines": index_lines,
        "user_lines": user_lines,
        "docs_count": docs_count,
    }


def load_murmurs(
    workspace_root: Path | None = None,
    install_dir: Path | None = None,
) -> list[str]:
    """Parse and return ambient murmur strings from murmurs.yaml."""
    murmurs_file: Path | None = None
    if workspace_root is not None:
        candidate = get_murmurs_path(workspace_root)
        if candidate.exists():
            murmurs_file = candidate

    if murmurs_file is None and install_dir is not None:
        candidate = get_murmurs_path(install_dir)
        if candidate.exists():
            murmurs_file = candidate

    if murmurs_file is None and workspace_root is None and install_dir is None:
        candidate = get_murmurs_path(WORKSPACE_ROOT)
        if candidate.exists():
            murmurs_file = candidate
        else:
            candidate = get_murmurs_path(INSTALL_DIR)
            if candidate.exists():
                murmurs_file = candidate

    murmurs: list[str] = []
    if murmurs_file is not None and murmurs_file.exists():
        try:
            raw = yaml.safe_load(murmurs_file.read_text(encoding="utf-8"))
            if raw and isinstance(raw, dict) and "murmurs" in raw:
                for m in raw["murmurs"]:
                    cleaned = re.sub(r"\[/?dim\]|[✦⚙⚡✿]", "", m).strip()
                    if cleaned:
                        murmurs.append(cleaned)
        except (OSError, yaml.YAMLError) as e:
            logger.error("Failed to load murmurs: %s", e)

    if not murmurs:
        murmurs = ["Citrine is ready. Standing by for instructions."]
    return murmurs


def get_system_info(
    workspace_root: Path | None = None,
    install_dir: Path | None = None,
    tool_registry: Any = None,
) -> dict[str, Any]:
    """Retrieve system identity, murmurs, skills, and tools for dashboard/inspector."""
    root = workspace_root if workspace_root is not None else WORKSPACE_ROOT
    inst = install_dir if install_dir is not None else INSTALL_DIR

    murmurs = load_murmurs(root, inst)

    # Skills
    skills: list[str] = []
    from src.core import workspace_manifest

    manifest = workspace_manifest.load(root)
    if manifest.skills:
        skills = sorted({
            str(s.get("name", "")).removesuffix(".md")
            for s in manifest.skills
            if s.get("name")
        })
    else:
        for candidate_dir in (root / "skills", inst / "skills"):
            if candidate_dir.exists():
                discovered = sorted({p.parent.name for p in candidate_dir.rglob("SKILL.md")})
                if not discovered:
                    discovered = sorted([p.name for p in candidate_dir.iterdir() if p.is_dir()])
                if discovered:
                    skills = discovered
                    break

    # Tools
    if tool_registry is None:
        try:
            import importlib

            mod = importlib.import_module("src.tools.registry")
            tool_registry = getattr(mod, "registry", None)
            if tool_registry is not None:
                tool_registry.discover_builtin_tools()
        except (ImportError, AttributeError, RuntimeError) as e:
            logger.debug("Could not resolve tool_registry for system info: %s", e)

    tools: list[str] = []
    disabled_tools: list[str] = []
    disabled_skills: list[str] = []
    if tool_registry is not None:
        tools = sorted([t for t in tool_registry.unlocked_tools if t != "final_answer"])
        disabled_tools = sorted([t for t in tool_registry.disabled_tools if t != "final_answer"])
        disabled_skills = sorted(tool_registry.disabled_skills)

    # Model
    model = citrine_config.get_active_model()

    return {
        "version": __version__,
        "model": model,
        "workspace": str(root),
        "workspace_name": root.name,
        "tools": tools,
        "skills": skills,
        "disabled_tools": disabled_tools,
        "disabled_skills": disabled_skills,
        "murmurs": murmurs,
        "memory": get_memory_metrics(root, inst),
    }


async def get_pulled_models() -> list[dict[str, Any]]:
    """Query backends configured in config.yaml and local Ollama instance for models."""
    import httpx

    citrine_config.reload()
    current_model = citrine_config.get_active_model()
    active_backend = (
        citrine_config.get("llm.active_backend")
        or citrine_config.get("llm.backend", "ollama")
    )
    models: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    # 1. Configured backends models
    backends_cfg = citrine_config.get("llm.backends", {})
    if isinstance(backends_cfg, dict):
        for backend_name, b_info in backends_cfg.items():
            if not isinstance(b_info, dict):
                continue
            configured_models = b_info.get("models", [])
            if isinstance(configured_models, list):
                for m in configured_models:
                    if not isinstance(m, str) or not m.strip():
                        continue
                    m_name = m.strip()
                    key = (m_name, backend_name)
                    if key not in seen:
                        seen.add(key)
                        models.append({
                            "name": m_name,
                            "backend": backend_name,
                            "size": "",
                            "family": backend_name,
                            "quantization": "",
                        })

    # 2. Query Ollama for pulled local models
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get("http://127.0.0.1:11434/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("models", []):
                    name = item.get("name") or item.get("model")
                    if not name:
                        continue
                    details = item.get("details", {})
                    family = details.get("family", "")
                    capabilities = item.get("capabilities", [])
                    if "embedding" in capabilities and "completion" not in capabilities:
                        continue
                    if "embed" in name.lower() or family.lower() == "nomic-bert":
                        continue

                    key = (name, "ollama")
                    if key not in seen:
                        seen.add(key)
                        models.append({
                            "name": name,
                            "backend": "ollama",
                            "size": details.get("parameter_size", ""),
                            "family": family or "ollama",
                            "quantization": details.get("quantization_level", ""),
                        })
    except Exception as e:  # noqa: BLE001
        logger.debug("Could not reach Ollama for pulled models: %s", e)

    # 3. Query OpenRouter models catalog (from cache or API)
    try:
        from src.core.openrouter_models import fetch_openrouter_models

        or_models = await fetch_openrouter_models(force=False, timeout=3.0)
        for om in or_models:
            key = (om.id, "openrouter")
            reasoning_dict = None
            if om.reasoning:
                reasoning_dict = {
                    "mandatory": om.reasoning.mandatory,
                    "supported_efforts": om.reasoning.supported_efforts,
                    "default_effort": om.reasoning.default_effort,
                    "default_enabled": om.reasoning.default_enabled,
                }
            elif "reasoning" in om.supported_parameters or "include_reasoning" in om.supported_parameters:
                reasoning_dict = {
                    "mandatory": False,
                    "supported_efforts": [],
                    "default_effort": None,
                    "default_enabled": None,
                }

            family = om.id.split("/")[0] if "/" in om.id else "openrouter"
            size_label = f"{om.context_length // 1000}k ctx" if om.context_length else ""

            if key not in seen:
                seen.add(key)
                models.append({
                    "name": om.id,
                    "label": om.name,
                    "backend": "openrouter",
                    "size": size_label,
                    "family": family,
                    "quantization": "",
                    "context_length": om.context_length,
                    "supports_tools": om.supports_tools,
                    "reasoning": reasoning_dict,
                })
            else:
                for existing in models:
                    if existing.get("name") == om.id and existing.get("backend") == "openrouter":
                        existing.setdefault("label", om.name)
                        existing.setdefault("supports_tools", om.supports_tools)
                        existing.setdefault("context_length", om.context_length)
                        if size_label and not existing.get("size"):
                            existing["size"] = size_label
                        if reasoning_dict and not existing.get("reasoning"):
                            existing["reasoning"] = reasoning_dict
                        break
    except Exception as e:  # noqa: BLE001
        logger.debug("Could not retrieve OpenRouter models: %s", e)

    # Ensure current model is present
    current_key = (current_model, active_backend)
    if current_key not in seen and not any(m["name"] == current_model for m in models):
        models.insert(0, {
            "name": current_model,
            "backend": active_backend,
            "size": "",
            "family": "active",
            "quantization": "",
        })

    return models
