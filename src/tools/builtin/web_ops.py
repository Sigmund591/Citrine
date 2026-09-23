# Citrine v0.3.0
# src/tools/builtin/web_ops.py
# Purpose: Built-in tools for web operations.
# Primary: web_search, fetch_url.

import asyncio
import threading
from typing import Annotated

from pydantic import Field

from src.tools.tool_executor import toolbox
from src.utils import llm_utils
from src.core import config as citrine_config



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


_trafilatura_lock = threading.Lock()

def _fetch_url(
    url: str,
) -> str:
    import urllib.request
    import urllib.error

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        timeout = 60

        MAX_FETCH_BYTES = 5_000_000

        with urllib.request.urlopen(req, timeout=timeout) as response:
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
            import trafilatura
            import concurrent.futures

            def _run_trafilatura():
                with _trafilatura_lock:
                    return trafilatura.extract(
                        html, include_comments=False, include_tables=True, favor_recall=True
                    )

            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = executor.submit(_run_trafilatura)
            try:
                text = future.result(timeout=20)
            except concurrent.futures.TimeoutError:
                raise TimeoutError("Trafilatura timed out after 20 seconds.")
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

            if not text:
                raise ValueError("Trafilatura returned empty.")
        except Exception:
            # Fallback to simple regex if trafilatura fails or isn't installed
            import re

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
