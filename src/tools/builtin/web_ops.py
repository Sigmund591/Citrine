# Citrine v0.1.5
# src/tools/builtin/web_ops.py
# Version: 2
# Purpose: Built-in tools for web operations.
# Primary: web_search, fetch_url.

from src.tools.tool_executor import mcp, get_executor
from pydantic import Field
from typing import Annotated, Any
from src.core import llm_utils
import asyncio


from typing import Literal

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

            text = trafilatura.extract(
                html, include_comments=False, include_tables=True, favor_recall=True
            )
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

        text = llm_utils.truncate_head(
            text,
            20000,
            suffix="\n\n[WARNING] Content truncated at 20,000 characters to protect get_executor() window limit.",
        )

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


@mcp.tool(
    name="research_op",
    description="Perform a web research operation.",
)
async def research_op(
    action: Literal["search", "fetch"],
    query: str | None = None,
    urls: list[str] | None = None,
    max_results: int | None = 5,
) -> str:
    if action == "search":
        if not query:
            return "[ERROR] 'query' is required for search."
        return await _web_search(query, max_results or 5)
    elif action == "fetch":
        if not urls:
            return "[ERROR] 'urls' list is required for fetch."
        return await _fetch_urls(urls)
    return "[ERROR] Invalid action."
