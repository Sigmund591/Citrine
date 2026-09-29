# Citrine v0.5.0
# src/core/probes.py
# Purpose: Interface-agnostic workspace, memory, and model discovery probes shared
#          by the TUI and web gateway. Capability state is injected, never imported.
#

import logging
import re
from pathlib import Path
from typing import Any

import yaml

from src.core import config as citrine_config

logger = logging.getLogger("citrine.core.probes")

__all__ = [
    "get_memory_metrics",
    "get_system_info",
    "get_pulled_models",
]


def get_memory_metrics(workspace_root: Path) -> dict[str, int]:
    """Calculate line counts and document counts from the memory subsystem."""
    mem_dir = workspace_root / ".citrine" / "memory"
    index_lines = 0
    user_lines = 0
    docs_count = 0

    idx_file = mem_dir / "MEMORY.md"
    if idx_file.exists():
        try:
            with open(idx_file, "r", encoding="utf-8") as f:
                index_lines = sum(1 for _ in f)
        except Exception:
            pass

    user_file = mem_dir / "USER.md"
    if user_file.exists():
        try:
            with open(user_file, "r", encoding="utf-8") as f:
                user_lines = sum(1 for _ in f)
        except Exception:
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


def get_system_info(
    workspace_root: Path | None = None,
    install_dir: Path | None = None,
    registry: Any = None,
) -> dict[str, Any]:
    """Retrieve system identity, murmurs, skills, and tools for dashboard/inspector.

    `registry` is any object exposing `unlocked_tools`, `disabled_tools` and
    `disabled_skills`; core must not import the tools layer, so callers inject it.
    """
    if workspace_root is None:
        workspace_root = Path.cwd()
    if install_dir is None:
        install_dir = workspace_root

    # Murmurs
    murmurs_file = workspace_root / ".citrine" / "murmurs.yaml"
    if not murmurs_file.exists():
        murmurs_file = install_dir / ".citrine" / "murmurs.yaml"

    murmurs: list[str] = []
    if murmurs_file.exists():
        try:
            raw = yaml.safe_load(murmurs_file.read_text(encoding="utf-8"))
            if raw and isinstance(raw, dict) and "murmurs" in raw:
                for m in raw["murmurs"]:
                    cleaned = re.sub(r"\[/?dim\]|[✦⚙⚡✿]", "", m).strip()
                    if cleaned:
                        murmurs.append(cleaned)
        except Exception as e:
            logger.error("Failed to load murmurs: %s", e)

    if not murmurs:
        murmurs = ["Citrine is ready. Standing by for instructions."]

    # Skills
    skills: list[str] = []
    skills_dir = workspace_root / "skills"
    if skills_dir.exists():
        skills = sorted(list({p.parent.name for p in skills_dir.rglob("SKILL.md")}))
        if not skills:
            skills = sorted([p.name for p in skills_dir.iterdir() if p.is_dir()])

    # Tools (omit final_answer from user capabilities display)
    tools: list[str] = []
    disabled_tools: list[str] = []
    disabled_skills: list[str] = []
    if registry is not None:
        tools = sorted(t for t in registry.unlocked_tools if t != "final_answer")
        disabled_tools = sorted(t for t in registry.disabled_tools if t != "final_answer")
        disabled_skills = sorted(registry.disabled_skills)

    # Model
    model = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "Citrine")

    return {
        "model": model,
        "workspace": str(workspace_root),
        "workspace_name": workspace_root.name,
        "tools": tools,
        "skills": skills,
        "disabled_tools": disabled_tools,
        "disabled_skills": disabled_skills,
        "murmurs": murmurs,
        "memory": get_memory_metrics(workspace_root),
    }


async def get_pulled_models() -> list[dict[str, Any]]:
    """Query backends configured in config.yaml and local Ollama instance for models."""
    import httpx

    citrine_config.reload()
    current_model = citrine_config.get("kernel.citrine_model") or citrine_config.get("citrine_model", "qwen3.5_9b_citrine:latest")
    active_backend = citrine_config.get("kernel.active_backend") or citrine_config.get("kernel.backend", "ollama")
    models: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    # 1. Configured backends models
    backends_cfg = citrine_config.get("kernel.backends", {})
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
    except Exception as e:
        logger.debug("Could not reach Ollama for pulled models: %s", e)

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
