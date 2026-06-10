# Citrine v0.0.9
# src/tools/builtin/web_ops.py
# Version: 1
# Purpose: Built-in tools for web operations.
# Primary: web_search, fetch_url.

from src.tools.tool_executor import mcp, get_executor
from pydantic import BaseModel, Field
from typing import Annotated, Any

class WebSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, description="The search query to look up on the web.")
    max_results: int = Field(default=5, description="Maximum number of results to return.")

@mcp.tool(name="web_search", description="Search the internet for real-time information or external documentation.")
def web_search(query: Annotated[str, Field(description="The search query to look up on the web.")], max_results: Annotated[int, Field(description="Maximum number of results to return.")] = 5) -> str:
    try:
        from ddgs import DDGS
        with DDGS() as ddgs:
            results = [r for r in ddgs.text(query, max_results=max_results)]
            if not results:
                return f"No results found for '{query}'."
            
            formatted = []
            for i, r in enumerate(results, 1):
                formatted.append(f"{i}. {r.get('title', 'No Title')}\n   URL: {r.get('href', 'No URL')}\n   Snippet: {r.get('body', 'No Snippet')}")
            
            return "\n\n".join(formatted)
    except ImportError:
        return "[ERROR] 'ddgs' library is not installed. Use 'pip install ddgs' to enable this tool."
    except Exception as e:
        return f"[ERROR] Web search failed: {e}"

class FetchUrlArgs(BaseModel):
    url: str = Field(..., min_length=1, description="The full URL to fetch (e.g. https://docs.python.org/...).")

@mcp.tool(name="fetch_url", description="Fetch and read the text content of a URL (e.g., docs, StackOverflow).")
def fetch_url(url: Annotated[str, Field(description="The full URL to fetch (e.g. https://docs.python.org/...).")]) -> str:
    import urllib.request
    import urllib.error
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        timeout = 60
        
        MAX_FETCH_BYTES = 5_000_000
        
        with urllib.request.urlopen(req, timeout=timeout) as response:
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
            
        if len(text) > 20000:
            text = text[:20000] + "\n\n[WARNING] Content truncated at 20,000 characters to protect get_executor() window limit."
            
        return text
    except Exception as e:
        return f"[ERROR] fetch_url failed: {e}"

class FetchUrlsArgs(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=5, description="A list of up to 5 URLs to fetch concurrently.")

@mcp.tool(name="fetch_urls", description="Fetch multiple URLs in parallel to reduce research latency.")
async def fetch_urls(urls: Annotated[list[str], Field(description="A list of up to 5 URLs to fetch concurrently.")]) -> str:
    import asyncio
    
    async def fetch_single(url: str):
        # Run the synchronous fetch_url in a background thread
        res = await asyncio.to_thread(fetch_url, url, get_executor())
        return f"=== Content from {url} ===\n{res}\n"
        
    tasks = [fetch_single(u) for u in urls]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    final_output = []
    for url, res in zip(urls, results):
        if isinstance(res, Exception):
            final_output.append(f"=== Content from {url} ===\n[ERROR] Parallel fetch failed: {res}\n")
        else:
            final_output.append(str(res))
            
    return "\n".join(final_output)
