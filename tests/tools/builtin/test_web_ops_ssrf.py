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


@pytest.mark.asyncio
async def test_fetch_url_prevents_dns_rebinding_at_connection_time():
    import socket
    call_count = 0
    orig_getaddrinfo = socket.getaddrinfo

    def rebinding_getaddrinfo(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if args[0] == "rebind.attacker.com":
            if call_count == 1:
                # Query 1 (validate_url_safety): returns public IP
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", args[1] or 80))]
            # Query 2 (connection attempt): attempts to rebind to loopback
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", args[1] or 80))]
        return orig_getaddrinfo(*args, **kwargs)

    with patch("socket.getaddrinfo", side_effect=rebinding_getaddrinfo):
        res = _fetch_url("http://rebind.attacker.com/")
        assert "[ERROR]" in res
        assert "private/internal IP address (127.0.0.1)" in res

