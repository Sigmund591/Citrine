# Citrine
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


@pytest.mark.asyncio
async def test_validate_url_safety_blocks_cgnat_and_shared_address_space():
    for url in [
        "http://100.64.0.1/admin",
        "http://100.127.255.254/status",
        "http://[::ffff:100.64.0.1]/internal",
    ]:
        with pytest.raises(ValueError) as excinfo:
            validate_url_safety(url)
        assert "private/internal IP address" in str(excinfo.value)


@pytest.mark.asyncio
async def test_safe_create_connection_dual_stack_failover():
    import socket
    from unittest.mock import MagicMock

    from src.tools.builtin.web_ops import safe_create_connection


    def mock_gai(*args, **kwargs):
        port = args[1] if len(args) > 1 else 80
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700::1111", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port)),
        ]

    # Simulate IPv6 unreachable (e.g. host has no IPv6 route), while IPv4 succeeds
    def mock_create_connection(addr, *args, **kwargs):
        ip, port = addr
        if ":" in ip:
            raise OSError(101, "Network is unreachable")
        return MagicMock(name="IPv4ConnectedSocket")

    with patch("socket.getaddrinfo", side_effect=mock_gai), patch("socket.create_connection", side_effect=mock_create_connection):
        sock = safe_create_connection(("dualstack.example.com", 80))
        assert sock is not None


@pytest.mark.asyncio
async def test_fetch_url_timeout_kills_worker_and_does_not_wedge_subsequent_extractions(
    tmp_path, monkeypatch
):
    """Timed-out trafilatura extraction must kill its worker and not block subsequent fetches."""
    import asyncio
    import os
    import sys

    from src.tools.builtin import web_ops

    fake_pkg = tmp_path / "fake_pkg"
    fake_pkg.mkdir()
    (fake_pkg / "trafilatura.py").write_text(
        "import os, pathlib, time\n"
        "def extract(html, **kwargs):\n"
        "    if 'HANG_FOREVER' in html:\n"
        "        pf = os.environ.get('CITRINE_TEST_HANG_PID')\n"
        "        if pf:\n"
        "            pathlib.Path(pf).write_text(str(os.getpid()), encoding='utf-8')\n"
        "        time.sleep(5.0)\n"
        "    return 'EXTRACTED_OK: ' + html\n",
        encoding="utf-8",
    )

    pid_file = tmp_path / "hang_worker.pid"
    monkeypatch.setenv("CITRINE_TEST_HANG_PID", str(pid_file))
    existing_pp = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv(
        "PYTHONPATH",
        f"{fake_pkg}{os.pathsep}{existing_pp}" if existing_pp else str(fake_pkg),
    )
    monkeypatch.syspath_prepend(str(fake_pkg))
    monkeypatch.delitem(sys.modules, "trafilatura", raising=False)
    monkeypatch.setattr(web_ops, "_TRAFILATURA_TIMEOUT_SECONDS", 0.4, raising=False)

    def _make_response(body: bytes):
        resp = MagicMock()
        resp.headers = {"Content-Type": "text/html"}
        resp.read.return_value = body
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    class FakeOpener:
        def open(self, req, timeout=60):
            if "hang" in req.full_url:
                return _make_response(b"<html><body>HANG_FOREVER fallback text</body></html>")
            return _make_response(b"<html><body>Fast second page</body></html>")

    def _is_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
                after_comm = fh.read().rsplit(")", 1)[-1].lstrip()
                return not after_comm.startswith(("Z", "X"))
        except OSError:
            return False

    with (
        patch("src.tools.builtin.web_ops.validate_url_safety"),
        patch("urllib.request.build_opener", return_value=FakeOpener()),
    ):
        res1 = await asyncio.wait_for(
            asyncio.to_thread(_fetch_url, "http://93.184.216.34/hang"),
            timeout=2.5,
        )
        assert "HANG_FOREVER fallback text" in res1
        assert pid_file.exists(), "Expected trafilatura worker PID file to be written"
        hung_pid = int(pid_file.read_text(encoding="utf-8").strip())
        assert hung_pid != os.getpid()

        deadline = asyncio.get_running_loop().time() + 0.5
        while _is_alive(hung_pid) and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        assert not _is_alive(hung_pid), f"Timed-out worker PID {hung_pid} still alive"

        res2 = await asyncio.wait_for(
            asyncio.to_thread(_fetch_url, "http://93.184.216.34/fast"),
            timeout=2.5,
        )
        assert "EXTRACTED_OK:" in res2



