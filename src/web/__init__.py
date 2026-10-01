# Citrine v0.5.0
# src/web/__init__.py
# Citrine Web UI Backend

from src.core.probes import is_web_available

WEB_DISABLED_NOTICE = (
    "[ERROR] Citrine Web UI requires 'fastapi', 'uvicorn', and 'websockets'.\n"
    "Install via: pip install citrine[web]"
)

__all__ = [
    "WEB_DISABLED_NOTICE",
    "is_web_available",
]
