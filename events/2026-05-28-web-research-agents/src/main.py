"""
Web Research Agent PoC
Accepts a company research question + URL, fetches page content,
extracts structured data via LLM, returns schema-validated JSON with citations.
"""
import asyncio
import logging
from dataclasses import dataclass

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

MIN_CONTENT_LENGTH = 200


class Citation(BaseModel):
    source_url: str
    snippet: str


class ResearchResult(BaseModel):
    company_name: str
    core_product_value: str
    target_audience: list[str]
    citations: list[Citation]


@dataclass
class FetchResult:
    content: str
    method: str  # "fast_path" or "unblocker"
    success: bool


async def fetch_with_unblocker(url: str) -> str:
    """Placeholder for headless browser / proxy fallback.

    Drop in Playwright, Bright Data, or browser-use here at the hackathon.
    For now returns mock HTML to keep the pipeline testable.
    """
    logger.info(f"[unblocker] Fetching {url} via heavy path (mock)")
    return (
        f"<html><body><h1>Mock Unblocker Result</h1>"
        f"<p>This is simulated content for {url} as if a headless browser "
        f"rendered it. Replace this function with a real unblocker at the event.</p>"
        f"</body></html>"
    )


async def fetch_page_content(url: str) -> FetchResult:
    """Two-tier fetcher: fast httpx path, fallback to unblocker on failure."""
    # Tier 1: fast path
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                url,
                headers={"User-Agent": "ResearchAgent/1.0"},
                timeout=30.0,
                follow_redirects=True,
            )

        if resp.status_code in (403, 429):
            logger.warning(f"[fast_path] {url} returned {resp.status_code}, escalating")
        elif len(resp.text) < MIN_CONTENT_LENGTH:
            logger.warning(f"[fast_path] {url} content too short ({len(resp.text)} chars), likely JS placeholder")
        else:
            return FetchResult(content=resp.text, method="fast_path", success=True)

    except httpx.HTTPError as e:
        logger.warning(f"[fast_path] {url} HTTP error: {e}, escalating")

    # Tier 2: heavy path fallback
    content = await fetch_with_unblocker(url)
    return FetchResult(content=content, method="unblocker", success=True)


async def retry_with_backoff(fn, max_retries: int = 3, base_delay: float = 2.0):
    """Retry an async callable with exponential backoff.

    Calls fn() up to max_retries times. Waits base_delay * 2^attempt seconds
    between retries. Raises the last exception if all attempts fail.
    """
    last_exception = None
    for attempt in range(max_retries):
        try:
            return await fn()
        except Exception as e:
            last_exception = e
            if attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt)
                logger.warning(f"[retry] Attempt {attempt + 1} failed: {e}. Retrying in {delay}s...")
                await asyncio.sleep(delay)
    raise last_exception


async def batch_fetch(urls: list[str], max_concurrent: int = 3) -> list[FetchResult]:
    """Fetch multiple URLs with bounded concurrency.

    Uses asyncio.Semaphore to limit concurrent requests, preventing
    thundering herd issues at volume.
    """
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _limited_fetch(url: str) -> FetchResult:
        async with semaphore:
            return await fetch_page_content(url)

    tasks = [_limited_fetch(url) for url in urls]
    return await asyncio.gather(*tasks)
