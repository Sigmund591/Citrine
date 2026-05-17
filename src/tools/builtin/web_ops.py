# Citrine v0.0.1
# src/tools/builtin/web_ops.py
# Version: 1
# Purpose: Built-in tools for web operations.
# Primary: web_search, fetch_url.

from src.tools.tool_executor import registry
from pydantic import BaseModel, Field
from typing import Optional, Any
import os
import glob
import subprocess
import json
import sys
from pathlib import Path

class WebSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, description="The search query to look up on the web.")
    max_results: int = Field(default=5, description="Maximum number of results to return.")

@registry.register(
    name="web_search",
    description="Search the internet for real-time information or external documentation.",
    schema=WebSearchArgs
)
def web_search(query: str, max_results: int = 5, context: Any = None) -> str:
    try:
        from ddgs import DDGS
        with DDGS() as ddgs:
            results = [r for r in ddgs.text(query, max_results=max_results)]
            if not results:
                return f"No results found for '{query}'."
            
            formatted = []
            for i, r in enumerate(results, 1):
                formatted.append(f"{i}. {r.get('title', 'No Title')}\n   URL: {r.get('href', 'No URL')}\n   Snippet: {r.get('body', 'No Snippet')}")
            
            return context._cap("\n\n".join(formatted))
    except ImportError:
        return "[ERROR] 'ddgs' library is not installed. Use 'pip install ddgs' to enable this tool."
    except Exception as e:
        return f"[ERROR] Web search failed: {e}"

class FetchUrlArgs(BaseModel):
    url: str = Field(..., min_length=1, description="The full URL to fetch (e.g. https://docs.python.org/...).")

@registry.register(
    name="fetch_url",
    description="Fetch and read the text content of a URL (e.g., docs, StackOverflow).",
    schema=FetchUrlArgs
)
def fetch_url(url: str, context: Any = None) -> str:
    import urllib.request
    import urllib.error
    import urllib.parse
    import socket
    import ipaddress

    def check_ssrf(check_url: str) -> str | None:
        parsed = urllib.parse.urlparse(check_url)
        if parsed.scheme not in ('http', 'https'):
            return f"Disallowed scheme '{parsed.scheme}'. Only http and https are allowed."
        
        hostname = parsed.hostname
        if not hostname:
            return "Invalid URL: missing hostname."
        
        try:
            addrinfo = socket.getaddrinfo(hostname, None)
        except socket.gaierror as e:
            return f"DNS resolution failed for {hostname}: {e}"
            
        for res in addrinfo:
            ip_str = res[4][0]
            ip = ipaddress.ip_address(ip_str)
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
                
            is_blocked = (
                ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified
                or ip in ipaddress.ip_network("100.64.0.0/10")
            )
            if is_blocked:
                return f"SSRF blocked: {hostname} resolves to restricted IP {ip}."
        return None

    class _SSRFSafeRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            err = check_ssrf(newurl)
            if err:
                raise urllib.error.HTTPError(newurl, code, f"SSRF-blocked redirect: {err}", headers, fp)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    try:
        err = check_ssrf(url)
        if err:
            return f"[ERROR] {err}"

        # Setup proxy bypass and custom opener
        proxy_handler = urllib.request.ProxyHandler({})
        redirect_handler = _SSRFSafeRedirectHandler()
        opener = urllib.request.build_opener(proxy_handler, redirect_handler)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        timeout = 60
        
        MAX_FETCH_BYTES = 5_000_000
        
        with opener.open(req, timeout=timeout) as response:
            ctype = response.headers.get("Content-Type", "").lower()
            if any(t in ctype for t in ("image/", "video/", "audio/", "application/octet-stream", "application/pdf")):
                return f"[ERROR] Refusing to fetch non-text content-type: {ctype}"
                
            raw = response.read(MAX_FETCH_BYTES + 1)
            if len(raw) > MAX_FETCH_BYTES:
                return f"[ERROR] Response exceeded {MAX_FETCH_BYTES} bytes. Refusing to load into memory."
                
            html = raw.decode('utf-8', errors='replace')
            
        try:
            import trafilatura
            text = trafilatura.extract(html, include_comments=False, include_tables=True, favor_recall=True)
            if not text:
                raise ValueError("Trafilatura returned empty.")
        except Exception:
            # Fallback to simple regex if trafilatura fails or isn't installed
            import re
            text = re.sub(r'<(script|style).*?>.*?</\1>', '', html, flags=re.IGNORECASE | re.DOTALL)
            text = re.sub(r'<[^>]+>', ' ', text)
            text = re.sub(r'\s+', ' ', text).strip()
            
        return context._cap(text)
    except Exception as e:
        return f"[ERROR] fetch_url failed: {e}"
