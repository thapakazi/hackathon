"""
Web Research Agent PoC
Accepts a company research question + URL, fetches page content,
extracts structured data via LLM, returns schema-validated JSON with citations.
"""
import asyncio
import json
import logging
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Awaitable

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

logger = logging.getLogger(__name__)

MIN_CONTENT_LENGTH = 200

# Patterns that indicate a bot wall / verification page despite HTTP 200
BOT_WALL_PATTERNS = [
    "please wait",
    "checking your browser",
    "verify you are human",
    "just a moment",
    "enable javascript",
    "captcha",
    "cloudflare",
    "access denied",
    "bot detection",
    "please verify",
]


def _is_bot_wall(html: str) -> bool:
    """Detect fake 200 responses that are actually bot verification pages."""
    lower = html.lower()
    return any(pattern in lower for pattern in BOT_WALL_PATTERNS)


EventCallback = Callable[[dict], Awaitable[None]] | None


async def _emit(callback: EventCallback, step: str, status: str, detail: str = "", duration_ms: float | None = None):
    """Emit a step event if callback is provided."""
    if callback:
        await callback({
            "step": step,
            "status": status,
            "detail": detail,
            "duration_ms": duration_ms,
            "timestamp": time.time(),
        })


class Citation(BaseModel):
    url: str
    title: str = ""
    quote_or_evidence: str = ""
    # Backward compat aliases
    @property
    def source_url(self) -> str:
        return self.url
    @property
    def snippet(self) -> str:
        return self.quote_or_evidence


class ResearchClaim(BaseModel):
    claim: str
    confidence: str = "medium"  # low, medium, high
    citations: list[Citation] = []


class ResearchResult(BaseModel):
    """Rich research report with claims, confidence, and open questions."""
    question: str = ""
    answer: str = ""
    company_name: str = ""
    core_product_value: str = ""
    target_audience: list[str] = []
    key_findings: list[ResearchClaim] = []
    open_questions: list[str] = []
    sources_consulted: list[Citation] = []
    citations: list[Citation] = []  # backward compat


# Alias for clarity in new code
ResearchReport = ResearchResult


@dataclass
class FetchResult:
    content: str
    method: str  # "fast_path", "playwright", or "browser_use"
    success: bool


async def fetch_with_playwright(url: str) -> str:
    """Tier 2: Render JS-heavy pages with Playwright. No LLM needed, free.

    Launches headless Chromium, waits for page to render, returns full HTML.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.warning("[playwright] Not installed. Install with: uv pip install playwright && playwright install chromium")
        return ""

    headless = os.getenv("PLAYWRIGHT_HEADLESS", "true").lower() != "false"
    logger.info(f"[playwright] Rendering {url} via Chromium (headless={headless})")
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=headless)
            page = await browser.new_page(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            await page.goto(url, wait_until="networkidle", timeout=30000)
            content = await page.content()
            await browser.close()

        if len(content) >= MIN_CONTENT_LENGTH:
            logger.info(f"[playwright] Got {len(content)} chars from {url}")
            return content
        else:
            logger.warning(f"[playwright] Content too short ({len(content)} chars) from {url}")
            return ""

    except Exception as e:
        logger.error(f"[playwright] Failed for {url}: {e}")
        return ""


async def fetch_with_browser_use(url: str) -> str:
    """Tier 3: AI-driven browser agent for complex navigation (consent walls, multi-step).

    Requires an LLM API key (GOOGLE_API_KEY or ANTHROPIC_API_KEY).
    Use when Playwright can't handle the page (login flows, consent clicks, etc).
    """
    try:
        from browser_use import Agent, Browser
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError:
        logger.warning("[browser-use] Not installed. Install with: uv pip install -e '.[browser]'")
        return ""

    if not os.getenv("GOOGLE_API_KEY"):
        logger.warning("[browser-use] No GOOGLE_API_KEY set, skipping browser-use")
        return ""

    logger.info(f"[browser-use] Fetching {url} via AI browser agent")
    try:
        browser = Browser()
        llm = ChatGoogleGenerativeAI(model="gemini-2.0-flash")
        agent = Agent(
            task=f"Navigate to {url} and extract ALL visible text content from the page. Return the complete text.",
            llm=llm,
            browser=browser,
        )
        result = await agent.run()
        await browser.close()

        content = result.final_result() if result.final_result() else ""
        if content:
            logger.info(f"[browser-use] Got {len(content)} chars from {url}")
            return f"<html><body>{content}</body></html>"
        else:
            logger.warning(f"[browser-use] Empty content for {url}")
            return ""

    except Exception as e:
        logger.error(f"[browser-use] Failed for {url}: {e}")
        return ""


async def fetch_with_brightdata(url: str) -> str:
    """Fetch via Bright Data Web Unlocker. Returns clean markdown, bypasses CAPTCHAs/blocks."""
    from src.brightdata import is_unlocker_configured, unlock_url

    if not is_unlocker_configured():
        logger.debug("[brightdata] Unlocker not configured, skipping")
        return ""

    logger.info(f"[brightdata] Unlocking {url}")
    try:
        result = await unlock_url(url)
        content = result.get("content", "")
        if content and len(content) >= MIN_CONTENT_LENGTH:
            logger.info(f"[brightdata] Got {len(content)} chars from {url}")
            return content
        logger.warning(f"[brightdata] Content too short ({len(content)} chars)")
        return ""
    except Exception as e:
        logger.error(f"[brightdata] Failed for {url}: {e}")
        return ""


async def fetch_page_content(url: str, event_callback: EventCallback = None) -> FetchResult:
    """Multi-tier fetcher: httpx → Bright Data → Playwright → browser-use."""
    # Tier 1: fast httpx path
    await _emit(event_callback, "fetch_tier1", "started", f"httpx GET {url}")
    t0 = time.time()
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                url,
                headers={"User-Agent": "ResearchAgent/1.0"},
                timeout=30.0,
                follow_redirects=True,
            )
        elapsed = (time.time() - t0) * 1000

        if resp.status_code in (403, 429):
            logger.warning(f"[fast_path] {url} returned {resp.status_code}, escalating to Playwright")
            await _emit(event_callback, "fetch_tier1", "escalated", f"HTTP {resp.status_code}", elapsed)
        elif len(resp.text) < MIN_CONTENT_LENGTH:
            logger.warning(f"[fast_path] {url} content too short ({len(resp.text)} chars), escalating to Playwright")
            await _emit(event_callback, "fetch_tier1", "escalated", f"content too short ({len(resp.text)} chars)", elapsed)
        elif _is_bot_wall(resp.text):
            logger.warning(f"[fast_path] {url} returned bot wall, escalating to Playwright")
            await _emit(event_callback, "bot_check", "detected", "bot wall pattern matched")
            await _emit(event_callback, "fetch_tier1", "escalated", "bot wall detected", elapsed)
        else:
            await _emit(event_callback, "fetch_tier1", "success", f"{resp.status_code} OK, {len(resp.text)} chars", elapsed)
            return FetchResult(content=resp.text, method="fast_path", success=True)

    except httpx.HTTPError as e:
        elapsed = (time.time() - t0) * 1000
        logger.warning(f"[fast_path] {url} HTTP error: {e}, escalating to Playwright")
        await _emit(event_callback, "fetch_tier1", "escalated", f"HTTP error: {e}", elapsed)

    # Tier 1b: Bright Data Web Unlocker (if configured)
    await _emit(event_callback, "fetch_brightdata", "started", f"Web Unlocker {url}")
    t0 = time.time()
    content = await fetch_with_brightdata(url)
    elapsed = (time.time() - t0) * 1000
    if content:
        await _emit(event_callback, "fetch_brightdata", "success", f"{len(content)} chars (markdown)", elapsed)
        return FetchResult(content=content, method="brightdata", success=True)
    await _emit(event_callback, "fetch_brightdata", "escalated", "not configured or failed", elapsed)

    # Tier 2: Playwright
    await _emit(event_callback, "fetch_tier2", "started", f"Playwright rendering {url}")
    t0 = time.time()
    content = await fetch_with_playwright(url)
    elapsed = (time.time() - t0) * 1000
    if content:
        await _emit(event_callback, "fetch_tier2", "success", f"{len(content)} chars", elapsed)
        return FetchResult(content=content, method="playwright", success=True)

    await _emit(event_callback, "fetch_tier2", "escalated", "empty or failed", elapsed)

    # Tier 3: browser-use
    logger.warning(f"[playwright] Failed or empty for {url}, escalating to browser-use")
    await _emit(event_callback, "fetch_tier3", "started", f"browser-use {url}")
    t0 = time.time()
    content = await fetch_with_browser_use(url)
    elapsed = (time.time() - t0) * 1000
    if content:
        await _emit(event_callback, "fetch_tier3", "success", f"{len(content)} chars", elapsed)
        return FetchResult(content=content, method="browser_use", success=True)

    await _emit(event_callback, "fetch_tier3", "failed", "all tiers exhausted", elapsed)
    logger.error(f"[fetch] All tiers failed for {url}")
    return FetchResult(content="", method="all_failed", success=False)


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


SYSTEM_PROMPT = """You are a production-minded web research analyst.
Rules:
- Answer the research question using only facts from the provided page content.
- Every claim must cite a source URL and a short evidence quote.
- Assign confidence (low/medium/high) to each finding based on source quality.
- List open questions for things that are unclear or contradictory.
- If a field cannot be determined, use "Unknown" for strings or empty lists for arrays.
- Keep the report compact and useful."""

# LLM backend: "openai", "gemini", "claude_cli", or "auto"
# Auto-detects: openai if OPENAI_API_KEY set, gemini if GOOGLE_API_KEY set, otherwise claude_cli
LLM_BACKEND = os.getenv("LLM_BACKEND", "auto")


def _get_llm_backend() -> str:
    """Determine which LLM backend to use."""
    if LLM_BACKEND != "auto":
        return LLM_BACKEND
    openai_key = os.getenv("OPENAI_API_KEY", "")
    if openai_key and not openai_key.startswith("your-"):
        return "openai"
    google_key = os.getenv("GOOGLE_API_KEY", "")
    if google_key and not google_key.startswith("your-"):
        return "gemini"
    return "claude_cli"


async def _call_llm_gemini(prompt: str) -> ResearchResult:
    """Call Google Gemini with structured output."""
    from google import genai

    client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": ResearchResult,
            "system_instruction": SYSTEM_PROMPT,
        },
    )
    return ResearchResult.model_validate_json(response.text)


async def _call_llm_openai(prompt: str) -> ResearchResult:
    """Call OpenAI with structured output via response_format."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI()
    response = await client.responses.parse(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        instructions=SYSTEM_PROMPT,
        input=prompt,
        text_format=ResearchResult,
    )
    return response.output_parsed


async def _call_llm_claude_cli(prompt: str) -> ResearchResult:
    """Call Claude via the claude CLI (free with Claude Code subscription).

    Shells out to `claude -p` with a prompt that asks for JSON output.
    """
    schema_hint = json.dumps(ResearchResult.model_json_schema(), indent=2)
    full_prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Respond ONLY with valid JSON matching this exact schema (no markdown, no explanation):\n"
        f"{schema_hint}\n\n"
        f"{prompt}"
    )

    logger.info("[llm] Using claude CLI backend")
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", full_prompt,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI failed (exit {proc.returncode}): {stderr.decode()}")

    raw = stdout.decode().strip()
    # Strip markdown fences if claude wraps the response
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])

    return ResearchResult.model_validate_json(raw)


async def _call_llm(prompt: str) -> ResearchResult:
    """Route to the configured LLM backend."""
    backend = _get_llm_backend()
    logger.info(f"[llm] Backend: {backend}")

    if backend == "openai":
        return await _call_llm_openai(prompt)
    elif backend == "gemini":
        return await _call_llm_gemini(prompt)
    elif backend == "claude_cli":
        return await _call_llm_claude_cli(prompt)
    else:
        raise ValueError(f"Unknown LLM_BACKEND: {backend}. Use 'openai', 'gemini', 'claude_cli', or 'auto'.")


async def extract_research(html_content: str, source_url: str, question: str, event_callback: EventCallback = None) -> ResearchResult:
    """Extract structured research data from HTML using LLM."""
    prompt = (
        f"Research question: {question}\n\n"
        f"Source URL: {source_url}\n\n"
        f"Page content:\n{html_content[:15000]}\n\n"
        f"Extract the company research data from the above content. "
        f"Set source_url in citations to: {source_url}"
    )
    backend = _get_llm_backend()
    await _emit(event_callback, "llm_extract", "started", f"backend: {backend}")
    t0 = time.time()
    try:
        result = await _call_llm(prompt)
        elapsed = (time.time() - t0) * 1000
        await _emit(event_callback, "llm_extract", "success", f"{backend}, {len(result.citations)} citations", elapsed)
    except Exception as e:
        elapsed = (time.time() - t0) * 1000
        await _emit(event_callback, "llm_extract", "failed", str(e), elapsed)
        raise

    await _emit(event_callback, "validation", "passed", f"{len(result.citations)} citations, {len(result.target_audience)} audiences")
    return result


def _merge_results(question: str, results: list[ResearchResult]) -> ResearchResult:
    """Merge multiple per-URL results into one unified report."""
    all_findings = []
    all_sources = []
    all_citations = []
    all_open_questions = []
    all_audiences = []
    seen_claims = set()
    seen_sources = set()
    seen_questions = set()

    # Pick best answer and company info from the result with most findings
    best = max(results, key=lambda r: len(r.key_findings))

    for r in results:
        for f in r.key_findings:
            if f.claim not in seen_claims:
                seen_claims.add(f.claim)
                all_findings.append(f)
        for s in r.sources_consulted:
            if s.url not in seen_sources:
                seen_sources.add(s.url)
                all_sources.append(s)
        for c in r.citations:
            if c.url not in seen_sources:
                seen_sources.add(c.url)
                all_citations.append(c)
            elif c not in all_citations:
                all_citations.append(c)
        for q in r.open_questions:
            if q not in seen_questions:
                seen_questions.add(q)
                all_open_questions.append(q)
        for a in r.target_audience:
            if a.lower() not in {x.lower() for x in all_audiences}:
                all_audiences.append(a)

    # Rebuild via dicts to avoid cross-reload class identity issues
    return ResearchResult.model_validate({
        "question": question,
        "answer": best.answer or results[0].answer,
        "company_name": best.company_name or results[0].company_name,
        "core_product_value": best.core_product_value or results[0].core_product_value,
        "target_audience": all_audiences,
        "key_findings": [f.model_dump() for f in all_findings],
        "open_questions": all_open_questions,
        "sources_consulted": [s.model_dump() for s in all_sources],
        "citations": [c.model_dump() for c in all_citations],
    })


async def discover_urls(question: str, max_results: int = 3, event_callback: EventCallback = None) -> list[str]:
    """Use Bright Data SERP to discover URLs for a research question."""
    from src.brightdata import is_configured, serp_search

    if not is_configured():
        logger.info("[discovery] Bright Data not configured, skipping SERP discovery")
        return []

    await _emit(event_callback, "serp_search", "started", f"searching: {question[:80]}")
    t0 = time.time()
    try:
        results = await serp_search(question, max_results=max_results)
        urls = [r["url"] for r in results.get("results", []) if r.get("url")]
        elapsed = (time.time() - t0) * 1000
        await _emit(event_callback, "serp_search", "success", f"{len(urls)} URLs found", elapsed)
        logger.info(f"[discovery] SERP found {len(urls)} URLs: {urls}")
        return urls
    except Exception as e:
        elapsed = (time.time() - t0) * 1000
        await _emit(event_callback, "serp_search", "failed", str(e), elapsed)
        logger.error(f"[discovery] SERP search failed: {e}")
        return []


async def run_research(question: str, urls: list[str] | None = None, max_concurrent: int = 3, event_callback: EventCallback = None) -> list[ResearchResult]:
    """Full research pipeline: discover URLs (if needed) → fetch → extract → validate.

    If urls is empty/None and Bright Data is configured, uses SERP to discover URLs.
    """
    semaphore = asyncio.Semaphore(max_concurrent)
    job_t0 = time.time()

    # URL discovery via SERP if no URLs provided
    if not urls:
        urls = await discover_urls(question, event_callback=event_callback)
        if not urls:
            logger.error("[pipeline] No URLs provided and SERP discovery failed/unavailable")
            await _emit(event_callback, "job", "failed", "No URLs to research", 0)
            return []

    async def _process_url(url: str) -> ResearchResult | None:
        async with semaphore:
            try:
                fetch_result = await retry_with_backoff(
                    lambda: fetch_page_content(url, event_callback=event_callback),
                    max_retries=3,
                    base_delay=2.0,
                )
            except Exception as e:
                logger.error(f"[pipeline] All retries failed for {url}: {e}")
                return None

            if not fetch_result.success or not fetch_result.content:
                logger.warning(f"[pipeline] Fetch returned empty/failed for {url}")
                return None

            try:
                return await extract_research(
                    html_content=fetch_result.content,
                    source_url=url,
                    question=question,
                    event_callback=event_callback,
                )
            except Exception as e:
                logger.error(f"[pipeline] Extraction failed for {url}: {e}")
                return None

    tasks = [_process_url(url) for url in urls]
    raw_results = await asyncio.gather(*tasks)
    per_url_results = [r for r in raw_results if r is not None]

    # Merge multiple per-URL results into one unified report
    if len(per_url_results) > 1:
        await _emit(event_callback, "merge", "started", f"merging {len(per_url_results)} results")
        merged = _merge_results(question, per_url_results)
        await _emit(event_callback, "merge", "success", f"{len(merged.key_findings)} findings, {len(merged.sources_consulted)} sources")
        results = [merged]
    else:
        results = per_url_results

    elapsed = (time.time() - job_t0) * 1000
    status = "completed" if results else "failed"
    await _emit(event_callback, "job", status, f"{len(results)} results, {elapsed:.0f}ms", elapsed)
    return results


async def main():
    """Entry point — run a demo research query."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

    # Demo: research a company from a URL
    question = "What is this company's core product and who is their target audience?"
    urls = [
        "https://openai.com/about",
        # Add more target URLs here
    ]

    logger.info(f"Starting research: {question}")
    logger.info(f"Target URLs: {urls}")

    results = await run_research(question=question, urls=urls)

    for i, result in enumerate(results):
        logger.info(f"\n--- Result {i + 1} ---")
        print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
