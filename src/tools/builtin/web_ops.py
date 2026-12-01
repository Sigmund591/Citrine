# Citrine
# src/tools/builtin/web_ops.py
# Purpose: Built-in tools for web operations.
# Primary: web_search, fetch_url.

import asyncio
import http.client
import ipaddress
import os
import re
import signal
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
from typing import Annotated

from pydantic import Field

from src.core import config as citrine_config
from src.tools.builtin.sys_ops import get_sanitized_env
from src.tools.registry import toolbox
from src.utils import llm_utils


def _is_ip_unsafe(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
        or str(ip) in ("169.254.169.254", "fd00:ec2::254")
    )


def safe_create_connection(
    address: tuple[str, int],
    timeout: float = socket._GLOBAL_DEFAULT_TIMEOUT,  # type: ignore
    source_address: tuple[str, int] | None = None,
):
    """Create a socket connection directly to a pre-validated safe IP address, eliminating TOCTOU DNS rebinding."""
    host, port = address
    clean_host = host.strip("[]").lower()

    blocked_hosts = {
        "localhost",
        "metadata.google.internal",
        "instance-data",
        "metadata",
    }
    if clean_host in blocked_hosts or any(
        clean_host.endswith(suffix)
        for suffix in (".localhost", ".local", ".internal", ".arpa")
    ):
        raise ValueError(f"Refusing to fetch private/internal host: {host}")

    resolved_ips: list[tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, str]] = []
    try:
        ip = ipaddress.ip_address(clean_host)
        resolved_ips.append((ip, clean_host))
    except ValueError:
        addr_info = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        for item in addr_info:
            sockaddr = item[4]
            ip_str = str(sockaddr[0])
            try:
                resolved_ips.append((ipaddress.ip_address(ip_str), ip_str))
            except ValueError:
                pass

    if not resolved_ips:
        raise ValueError(f"Could not resolve host: {host}")

    for ip, _ in resolved_ips:
        if _is_ip_unsafe(ip):
            raise ValueError(
                f"Refusing to fetch URL resolving to private/internal IP address ({ip}): {host}"
            )

    # Attempt connection across validated safe IP literals in sequence (RFC 8305 fallback)
    err = None
    for _, safe_ip_str in resolved_ips:
        try:
            return socket.create_connection((safe_ip_str, port), timeout, source_address)
        except OSError as e:
            err = e
            continue

    if err is not None:
        raise err
    raise OSError(f"Failed to connect to any resolved address for {host}")



class SafeHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = safe_create_connection


class SafeHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = safe_create_connection


class SafeHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(SafeHTTPConnection, req)


class SafeHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(SafeHTTPSConnection, req)


async def _web_search(
    query: str,
    max_results: int = 5,
) -> str:
    def _blocking_io():
        try:
            from ddgs import DDGS

            with DDGS() as ddgs:
                results = [r for r in ddgs.text(query, max_results=max_results)]
                if not results:
                    return f"No results found for '{query}'."

                formatted = []
                for i, r in enumerate(results, 1):
                    formatted.append(
                        f"{i}. {r.get('title', 'No Title')}\n   URL: {r.get('href', 'No URL')}\n   Snippet: {r.get('body', 'No Snippet')}"
                    )

                return "\n\n".join(formatted)
        except ImportError:
            return "[ERROR] 'ddgs' library is not installed. Use 'pip install ddgs' to enable this tool."
        except Exception as e:
            return f"[ERROR] Web search failed: {e}"

    return await asyncio.to_thread(_blocking_io)


_TRAFILATURA_TIMEOUT_SECONDS: float = 20.0
_TRAFILATURA_SCRIPT = (
    "import sys, trafilatura\n"
    "html = sys.stdin.buffer.read().decode('utf-8', errors='replace')\n"
    "out = trafilatura.extract("
    "html, include_comments=False, include_tables=True, favor_recall=True"
    ")\n"
    "if out:\n"
    "    sys.stdout.buffer.write(out.encode('utf-8'))\n"
)


def _kill_and_reap_sync_proc(proc: subprocess.Popen[bytes], *, use_new_session: bool) -> None:
    """Force-kill a synchronous child process (and its POSIX process group) and reap it."""
    killed = False
    if use_new_session and os.name == "posix" and isinstance(proc.pid, int) and proc.pid > 0:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            killed = True
        except ProcessLookupError:
            killed = True
        except OSError:
            killed = False
    if not killed and proc.poll() is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        proc.communicate(timeout=2.0)
    except Exception:
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass


def _extract_with_trafilatura(html: str, timeout: float | None = None) -> str | None:
    """Run trafilatura HTML extraction in an isolated child process with hard timeout kill."""
    effective_timeout = _TRAFILATURA_TIMEOUT_SECONDS if timeout is None else timeout
    use_new_session = os.name == "posix"
    proc = subprocess.Popen(
        [sys.executable, "-c", _TRAFILATURA_SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=use_new_session,
        env=get_sanitized_env(),
    )
    try:
        stdout_bytes, _ = proc.communicate(
            input=html.encode("utf-8", errors="replace"),
            timeout=effective_timeout,
        )
    except subprocess.TimeoutExpired as e:
        _kill_and_reap_sync_proc(proc, use_new_session=use_new_session)
        raise TimeoutError(
            f"Trafilatura timed out after {effective_timeout} seconds."
        ) from e
    except BaseException:
        _kill_and_reap_sync_proc(proc, use_new_session=use_new_session)
        raise

    if proc.returncode != 0:
        return None
    extracted = stdout_bytes.decode("utf-8", errors="replace").strip()
    return extracted or None


def validate_url_safety(url: str) -> None:
    """Validate that a URL is safe to fetch and not targeting internal/private services or metadata."""
    import urllib.parse

    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Blocked scheme '{parsed.scheme}': only http and https are permitted.")

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Invalid URL: missing host component.")

    # Strip square brackets from IPv6 hostnames
    clean_host = hostname.strip("[]").lower()

    # Block well-known internal / metadata hostnames
    blocked_hosts = {
        "localhost",
        "metadata.google.internal",
        "instance-data",
        "metadata",
    }
    if clean_host in blocked_hosts or any(
        clean_host.endswith(suffix)
        for suffix in (".localhost", ".local", ".internal", ".arpa")
    ):
        raise ValueError(f"Refusing to fetch private/internal host: {hostname}")

    # Check if host is direct IP literal or resolves to IP
    try:
        resolved_ips = []
        try:
            ip = ipaddress.ip_address(clean_host)
            resolved_ips.append(ip)
        except ValueError:
            # Host is a domain name — resolve it
            addr_info = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
            for item in addr_info:
                sockaddr = item[4]
                ip_str = sockaddr[0]
                try:
                    resolved_ips.append(ipaddress.ip_address(ip_str))
                except ValueError:
                    pass

        if not resolved_ips:
            raise ValueError(f"Could not resolve host: {hostname}")

        for ip in resolved_ips:
            if _is_ip_unsafe(ip):
                raise ValueError(
                    f"Refusing to fetch URL resolving to private/internal IP address ({ip}): {url}"
                )
    except socket.gaierror as e:
        raise ValueError(f"Failed to resolve host '{hostname}': {e}") from e


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Intercept and validate all HTTP redirects to prevent SSRF bypass via redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url_safety(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_url(
    url: str,
) -> str:
    import urllib.error
    import urllib.request

    try:
        validate_url_safety(url)
    except ValueError as e:
        return f"[ERROR] Blocked unsafe URL: {e}"

    try:
        opener = urllib.request.build_opener(
            SafeRedirectHandler,
            SafeHTTPHandler,
            SafeHTTPSHandler,
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        timeout = 60

        MAX_FETCH_BYTES = 5_000_000

        with opener.open(req, timeout=timeout) as response:
            ctype = response.headers.get("Content-Type", "").lower()
            if any(
                t in ctype
                for t in (
                    "image/",
                    "video/",
                    "audio/",
                    "application/octet-stream",
                    "application/pdf",
                )
            ):
                return f"[ERROR] Refusing to fetch non-text content-type: {ctype}"

            raw = response.read(MAX_FETCH_BYTES + 1)
            if len(raw) > MAX_FETCH_BYTES:
                return f"[ERROR] Response exceeded {MAX_FETCH_BYTES} bytes. Refusing to load into memory."

            html = raw.decode("utf-8", errors="replace")

        try:
            extracted = _extract_with_trafilatura(html)
            if not extracted:
                raise ValueError("Trafilatura returned empty.")
            text = extracted
        except Exception:
            # Fallback to simple regex if trafilatura fails, times out, or isn't installed
            text = re.sub(
                r"<(script|style).*?>.*?</\1>",
                "",
                html,
                flags=re.IGNORECASE | re.DOTALL,
            )
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text).strip()

        # Respect the same global tool-result budget agent_loop.py enforces
        # (agent.max_tool_result_chars) instead of a hardcoded cap that could
        # exceed it and let content through this tool only for the agent loop
        # to immediately intercept and archive it to disk.
        budget_chars = int(citrine_config.get("agent.max_tool_result_chars", 12000))
        suffix = f"\n\n[WARNING] Content truncated at {budget_chars:,} characters to protect the context window limit."
        text = llm_utils.truncate_head(text, max(0, budget_chars - len(suffix)), suffix=suffix)

        return text
    except Exception as e:
        return f"[ERROR] fetch_url failed: {e}"


async def _fetch_urls(
    urls: list[str],
) -> str:

    async def fetch_single(url: str):
        # Run the synchronous _fetch_url in a background thread
        res = await asyncio.to_thread(_fetch_url, url)
        return f"=== Content from {url} ===\n{res}\n"

    tasks = [fetch_single(u) for u in urls]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    final_output = []
    for url, res in zip(urls, results):
        if isinstance(res, Exception):
            final_output.append(
                f"=== Content from {url} ===\n[ERROR] Parallel fetch failed: {res}\n"
            )
        else:
            final_output.append(str(res))

    return "\n".join(final_output)


@toolbox.tool(
    name="web_search",
    description="Perform a web search. Append the current year for 'latest' information.",
)
async def web_search(
    query: Annotated[str, Field(description="Search query string.")],
    max_results: Annotated[
        int, Field(description="Maximum number of search results to return (default: 5).")
    ] = 5,
) -> str:
    if not query:
        return "[ERROR] 'query' is required for search."
    return await _web_search(query, max_results)


@toolbox.tool(
    name="read_urls",
    description="Fetch and extract text content from a list of URLs.",
)
async def read_urls(
    urls: Annotated[
        list[str], Field(description="List of HTTP/HTTPS URLs to fetch and extract text from.")
    ],
) -> str:
    if not urls:
        return "[ERROR] 'urls' list is required for fetch."
    return await _fetch_urls(urls)
