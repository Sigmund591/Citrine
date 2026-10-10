# Citrine
# src/web/security.py
# Purpose: Single source of truth for Web UI origin validation and CSRF/CSWSH defenses.

import logging
import urllib.parse

from fastapi import Request
from fastapi.responses import JSONResponse

from src.core import config as citrine_config

logger = logging.getLogger("citrine.web.security")

__all__ = ["is_allowed_origin", "validate_origin_middleware"]


def is_allowed_origin(origin: str | None) -> bool:
    """Validate whether an Origin or Referer URI is authorized to access the Web UI."""
    if not origin:
        return True
    try:
        parsed = urllib.parse.urlsplit(origin)
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return False
        allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
        allowed_origins = set(citrine_config.get("web.allowed_origins", []))
        return hostname in allowed_hosts or origin in allowed_origins
    except Exception:
        return False


async def validate_origin_middleware(request: Request, call_next):
    """Reject cross-origin HTTP requests and state mutations from unauthorized origins."""
    # Defend against browser cross-site requests via Fetch Metadata
    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site == "cross-site":
        logger.warning(
            "Rejected cross-site HTTP request via Sec-Fetch-Site header: %s %s",
            request.method,
            request.url.path,
        )
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: Cross-site request rejected."},
        )

    origin = request.headers.get("origin")
    if origin and not is_allowed_origin(origin):
        logger.warning("Rejected cross-origin HTTP request from unauthorized origin: %s", origin)
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: Cross-origin request rejected."},
        )

    # For mutating requests (POST, PUT, DELETE, PATCH), verify Referer if Origin is omitted
    if request.method in ("POST", "PUT", "DELETE", "PATCH") and not origin:
        referer = request.headers.get("referer")
        if referer and not is_allowed_origin(referer):
            logger.warning("Rejected mutating HTTP request from unauthorized referer: %s", referer)
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden: Cross-origin request rejected."},
            )

    return await call_next(request)
