# Citrine v0.3.0
# tests/tools/builtin/test_web_ops_ssrf.py
# Purpose: Regression & security tests for SSRF protection in read_urls / _fetch_url.

from unittest.mock import MagicMock, patch

import pytest

from src.tools.builtin.web_ops import (
    SafeRedirectHandler,
    _fetch_url,
    read_urls,
    validate_url_safety,
)


@pytest.mark.asyncio
async def test_fetch_url_blocks_file_scheme():
    res = _fetch_url("file:///etc/hosts")
    assert "[ERROR]" in res
    assert "Blocked" in res or "Refusing" in res or "Invalid scheme" in res
    assert "127.0.0.1" not in res  # Must not contain file content


@pytest.mark.asyncio
async def test_fetch_url_blocks_loopback_ip():
    res = _fetch_url("http://127.0.0.1:8000/api/system/info")
    assert "[ERROR]" in res
    assert "Blocked" in res or "Refusing" in res or "private/internal" in res.lower()


@pytest.mark.asyncio
async def test_fetch_url_blocks_localhost():
    res = _fetch_url("http://localhost:8000/api/system/info")
    assert "[ERROR]" in res
    assert "Blocked" in res or "Refusing" in res or "private/internal" in res.lower()


@pytest.mark.asyncio
async def test_fetch_url_blocks_cloud_metadata():
    res = _fetch_url("http://169.254.169.254/latest/meta-data/")
    assert "[ERROR]" in res
    assert "Blocked" in res or "Refusing" in res or "private/internal" in res.lower()


@pytest.mark.asyncio
async def test_fetch_url_blocks_rfc1918_private_ips():
    for url in [
        "http://10.0.0.1/admin",
        "http://192.168.1.1/router",
        "http://172.16.0.1/status",
    ]:
        res = _fetch_url(url)
        assert "[ERROR]" in res
        assert "Blocked" in res or "Refusing" in res or "private/internal" in res.lower()


@pytest.mark.asyncio
async def test_fetch_url_blocks_ipv6_loopback():
    res = _fetch_url("http://[::1]:8000/api/system/info")
    assert "[ERROR]" in res
    assert "Blocked" in res or "Refusing" in res or "private/internal" in res.lower()


@pytest.mark.asyncio
async def test_safe_redirect_handler_blocks_redirect_to_private_ip():
    handler = SafeRedirectHandler()
    req = MagicMock()
    # Attempt redirecting to metadata service
    with pytest.raises(ValueError) as excinfo:
        handler.redirect_request(
            req, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/"
        )
    assert "private/internal IP address" in str(excinfo.value)


@pytest.mark.asyncio
async def test_safe_redirect_handler_blocks_redirect_to_file():
    handler = SafeRedirectHandler()
    req = MagicMock()
    with pytest.raises(ValueError) as excinfo:
        handler.redirect_request(
            req, None, 302, "Found", {}, "file:///etc/passwd"
        )
    assert "Blocked scheme" in str(excinfo.value)


@pytest.mark.asyncio
async def test_read_urls_tool_blocks_malicious_urls():
    urls = [
        "file:///etc/shadow",
        "http://127.0.0.1:8000/api/system/info",
        "http://169.254.169.254/latest/meta-data/",
    ]
    output = await read_urls(urls)
    assert "[ERROR] Blocked unsafe URL" in output
    assert "/etc/shadow" in output
    assert "root:" not in output


@pytest.mark.asyncio
async def test_dns_rebinding_resolving_to_loopback_is_blocked():
    with patch("socket.getaddrinfo") as mock_gai:
        # Mock DNS resolution returning 127.0.0.1 for an innocent-looking domain
        mock_gai.return_value = [
            (2, 1, 6, "", ("127.0.0.1", 80))
        ]
        with pytest.raises(ValueError) as excinfo:
            validate_url_safety("http://innocent-looking-domain.com/secret")
        assert "private/internal IP address (127.0.0.1)" in str(excinfo.value)
