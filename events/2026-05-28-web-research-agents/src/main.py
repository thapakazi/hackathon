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
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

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
    """Fetch page content using browser-use AI agent for JS-heavy pages.

    Falls back to mock content if browser-use is not installed.
    Requires GOOGLE_API_KEY env var for the LLM that drives the browser.
    """
    try:
        from browser_use import Agent, Browser
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError:
        logger.warning("[unblocker] browser-use not installed, returning mock content. Install with: uv pip install -e '.[browser]'")
        return (
            f"<html><body><h1>Mock Unblocker Result</h1>"
            f"<p>This is simulated content for {url}. "
            f"Install browser-use for real browser fallback.</p>"
            f"</body></html>"
        )

    logger.info(f"[unblocker] Fetching {url} via browser-use agent")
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
            logger.info(f"[unblocker] Successfully extracted {len(content)} chars from {url}")
            return f"<html><body>{content}</body></html>"
        else:
            logger.warning(f"[unblocker] browser-use returned empty content for {url}")
            return f"<html><body><p>No content extracted from {url}</p></body></html>"

    except Exception as e:
        logger.error(f"[unblocker] browser-use failed for {url}: {e}")
        return f"<html><body><p>Browser fetch failed for {url}: {e}</p></body></html>"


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


SYSTEM_PROMPT = """You are a research analyst. Extract structured company data from the provided web page content.
Rules:
- Only use information visible in the provided text. Do not infer or hallucinate.
- Every fact must be backed by a snippet from the source.
- If a field cannot be determined from the content, use "Unknown" for strings or an empty list for arrays."""

# LLM backend: "claude_cli" (free, uses claude code CLI), "gemini" (needs GOOGLE_API_KEY)
# Auto-detects: uses gemini if GOOGLE_API_KEY is set, otherwise claude_cli
LLM_BACKEND = os.getenv("LLM_BACKEND", "auto")


def _get_llm_backend() -> str:
    """Determine which LLM backend to use."""
    if LLM_BACKEND != "auto":
        return LLM_BACKEND
    if os.getenv("GOOGLE_API_KEY"):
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

    if backend == "gemini":
        return await _call_llm_gemini(prompt)
    elif backend == "claude_cli":
        return await _call_llm_claude_cli(prompt)
    else:
        raise ValueError(f"Unknown LLM_BACKEND: {backend}. Use 'gemini', 'claude_cli', or 'auto'.")


async def extract_research(html_content: str, source_url: str, question: str) -> ResearchResult:
    """Extract structured research data from HTML using LLM.

    Sends page content + question to the model, receives schema-validated output.
    """
    prompt = (
        f"Research question: {question}\n\n"
        f"Source URL: {source_url}\n\n"
        f"Page content:\n{html_content[:15000]}\n\n"  # truncate to avoid token limits
        f"Extract the company research data from the above content. "
        f"Set source_url in citations to: {source_url}"
    )
    return await _call_llm(prompt)


async def run_research(question: str, urls: list[str], max_concurrent: int = 3) -> list[ResearchResult]:
    """Full research pipeline: fetch all URLs -> extract data -> return validated results.

    Orchestrates the complete flow with bounded concurrency and retry logic.
    """
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _process_url(url: str) -> ResearchResult | None:
        async with semaphore:
            # Fetch with retry
            try:
                fetch_result = await retry_with_backoff(
                    lambda: fetch_page_content(url),
                    max_retries=3,
                    base_delay=2.0,
                )
            except Exception as e:
                logger.error(f"[pipeline] All retries failed for {url}: {e}")
                return None

            if not fetch_result.success or not fetch_result.content:
                logger.warning(f"[pipeline] Fetch returned empty/failed for {url}")
                return None

            # Extract structured data
            try:
                return await extract_research(
                    html_content=fetch_result.content,
                    source_url=url,
                    question=question,
                )
            except Exception as e:
                logger.error(f"[pipeline] Extraction failed for {url}: {e}")
                return None

    tasks = [_process_url(url) for url in urls]
    raw_results = await asyncio.gather(*tasks)
    return [r for r in raw_results if r is not None]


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
