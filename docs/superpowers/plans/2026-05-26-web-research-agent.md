# Web Research Agent PoC — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a single-script Python agent that takes a company research question + URL, scrapes the page with fast-path/fallback strategy, extracts structured data via LLM, and returns schema-validated JSON with citations.

**Architecture:** A single `main.py` with clearly separated async functions: 2-tier fetcher (httpx fast → placeholder unblocker fallback), LLM extraction via `google-genai` structured outputs, Pydantic v2 validation, bounded concurrency via `asyncio.Semaphore(3)`, and exponential backoff retry wrapper. Everything runs through `asyncio.run(main())`.

**Tech Stack:** Python 3.11, uv, httpx, pydantic v2, google-genai SDK, asyncio

---

## File Structure

```
events/2026-05-28-web-research-agents/
  .venv/                    # already created
  src/
    main.py                 # the single entry point — all agent logic
  tests/
    test_models.py          # Pydantic schema tests
    test_fetcher.py         # fetch + fallback tests
    test_retry.py           # retry/backoff tests
    test_concurrency.py     # semaphore + batch runner tests
    test_extraction.py      # LLM extraction tests (mocked)
    test_pipeline.py        # end-to-end pipeline test
  pyproject.toml            # uv project config + deps
  .env.example              # API key template
```

---

### Task 1: Project Setup + Dependencies

**Files:**
- Create: `events/2026-05-28-web-research-agents/pyproject.toml`
- Create: `events/2026-05-28-web-research-agents/.env.example`

- [ ] **Step 1: Create pyproject.toml**

```toml
[project]
name = "web-research-agent"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = [
    "httpx>=0.27",
    "pydantic>=2.0",
    "google-genai>=1.0",
    "python-dotenv>=1.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-asyncio>=0.24",
]
```

- [ ] **Step 2: Create .env.example**

```
GOOGLE_API_KEY=your-gemini-api-key-here
```

- [ ] **Step 3: Install dependencies**

Run:
```bash
cd events/2026-05-28-web-research-agents
uv pip install -e ".[dev]"
```

Expected: all packages install successfully.

- [ ] **Step 4: Create empty src and tests dirs**

Run:
```bash
mkdir -p src tests
touch src/__init__.py tests/__init__.py
```

- [ ] **Step 5: Verify pytest runs**

Run:
```bash
uv run pytest --co -q
```

Expected: `no tests ran` (no errors)

- [ ] **Step 6: Commit**

```bash
git add events/2026-05-28-web-research-agents/pyproject.toml \
        events/2026-05-28-web-research-agents/.env.example \
        events/2026-05-28-web-research-agents/src/__init__.py \
        events/2026-05-28-web-research-agents/tests/__init__.py
git commit -m "chore: scaffold web-research-agent project with uv"
```

---

### Task 2: Pydantic Schema Models

**Files:**
- Create: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_models.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_models.py
import pytest
from pydantic import ValidationError
from src.main import Citation, ResearchResult


def test_citation_valid():
    c = Citation(source_url="https://example.com", snippet="some text")
    assert c.source_url == "https://example.com"
    assert c.snippet == "some text"


def test_citation_missing_fields():
    with pytest.raises(ValidationError):
        Citation()


def test_research_result_valid():
    result = ResearchResult(
        company_name="Acme Corp",
        core_product_value="Cloud widgets for enterprise",
        target_audience=["developers", "CTOs"],
        citations=[
            Citation(source_url="https://acme.com", snippet="cloud widgets")
        ],
    )
    assert result.company_name == "Acme Corp"
    assert len(result.citations) == 1
    assert len(result.target_audience) == 2


def test_research_result_empty_citations():
    result = ResearchResult(
        company_name="Acme",
        core_product_value="widgets",
        target_audience=["devs"],
        citations=[],
    )
    assert result.citations == []


def test_research_result_missing_required():
    with pytest.raises(ValidationError):
        ResearchResult(company_name="Acme")
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_models.py -v
```

Expected: FAIL — `ImportError: cannot import name 'Citation' from 'src.main'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/main.py
"""
Web Research Agent PoC
Accepts a company research question + URL, fetches page content,
extracts structured data via LLM, returns schema-validated JSON with citations.
"""
from pydantic import BaseModel


class Citation(BaseModel):
    source_url: str
    snippet: str


class ResearchResult(BaseModel):
    company_name: str
    core_product_value: str
    target_audience: list[str]
    citations: list[Citation]
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_models.py -v
```

Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_models.py
git commit -m "feat: add Citation and ResearchResult Pydantic models"
```

---

### Task 3: Fast Path Fetcher (Tier 1 — httpx)

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_fetcher.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_fetcher.py
import pytest
import httpx
from unittest.mock import AsyncMock, patch
from src.main import fetch_page_content, FetchResult


@pytest.mark.asyncio
async def test_fast_path_success():
    """Fast path returns content when HTTP 200 + enough content."""
    mock_response = httpx.Response(
        200,
        text="<html><body>" + "x" * 500 + "</body></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        result = await fetch_page_content("https://example.com")
    assert result.content is not None
    assert result.method == "fast_path"
    assert result.success is True


@pytest.mark.asyncio
async def test_fast_path_403_escalates():
    """403 response triggers fallback to unblocker."""
    mock_403 = httpx.Response(
        403,
        text="Forbidden",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_403):
        result = await fetch_page_content("https://example.com")
    assert result.method == "unblocker"


@pytest.mark.asyncio
async def test_fast_path_short_content_escalates():
    """Suspiciously short HTML (JS placeholder) triggers fallback."""
    mock_short = httpx.Response(
        200,
        text="<html><div id='root'></div></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_short):
        result = await fetch_page_content("https://example.com")
    assert result.method == "unblocker"


@pytest.mark.asyncio
async def test_fast_path_429_escalates():
    """Rate limited response triggers fallback."""
    mock_429 = httpx.Response(
        429,
        text="Too Many Requests",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_429):
        result = await fetch_page_content("https://example.com")
    assert result.method == "unblocker"
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_fetcher.py -v
```

Expected: FAIL — `ImportError: cannot import name 'fetch_page_content'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/main.py` after the models:

```python
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

MIN_CONTENT_LENGTH = 200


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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_fetcher.py -v
```

Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_fetcher.py
git commit -m "feat: add 2-tier fetcher with fast path and unblocker fallback"
```

---

### Task 4: Exponential Backoff Retry Wrapper

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_retry.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_retry.py
import pytest
from unittest.mock import AsyncMock, patch
from src.main import retry_with_backoff


@pytest.mark.asyncio
async def test_retry_succeeds_first_try():
    fn = AsyncMock(return_value="ok")
    result = await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert result == "ok"
    assert fn.call_count == 1


@pytest.mark.asyncio
async def test_retry_succeeds_after_failures():
    fn = AsyncMock(side_effect=[Exception("fail"), Exception("fail"), "ok"])
    result = await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert result == "ok"
    assert fn.call_count == 3


@pytest.mark.asyncio
async def test_retry_exhausted_raises():
    fn = AsyncMock(side_effect=Exception("always fails"))
    with pytest.raises(Exception, match="always fails"):
        await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert fn.call_count == 3
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_retry.py -v
```

Expected: FAIL — `ImportError: cannot import name 'retry_with_backoff'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/main.py`:

```python
import asyncio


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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_retry.py -v
```

Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_retry.py
git commit -m "feat: add exponential backoff retry wrapper"
```

---

### Task 5: Bounded Concurrency Batch Runner

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_concurrency.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_concurrency.py
import pytest
import asyncio
import time
from src.main import batch_fetch


@pytest.mark.asyncio
async def test_batch_fetch_returns_all_results():
    """batch_fetch processes all URLs and returns results for each."""
    urls = ["https://a.com", "https://b.com", "https://c.com"]
    results = await batch_fetch(urls, max_concurrent=3)
    assert len(results) == 3
    assert all(r.success for r in results)


@pytest.mark.asyncio
async def test_batch_fetch_respects_concurrency_limit():
    """No more than max_concurrent fetches run at the same time."""
    active = 0
    max_active = 0

    original_fetch = None

    async def tracking_fetch(url):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        active -= 1
        from src.main import FetchResult
        return FetchResult(content="ok", method="fast_path", success=True)

    import src.main
    original_fetch = src.main.fetch_page_content
    src.main.fetch_page_content = tracking_fetch
    try:
        urls = [f"https://{i}.com" for i in range(10)]
        await batch_fetch(urls, max_concurrent=3)
        assert max_active <= 3
    finally:
        src.main.fetch_page_content = original_fetch
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_concurrency.py -v
```

Expected: FAIL — `ImportError: cannot import name 'batch_fetch'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/main.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_concurrency.py -v
```

Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_concurrency.py
git commit -m "feat: add bounded concurrency batch runner"
```

---

### Task 6: LLM Structured Extraction Layer

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_extraction.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_extraction.py
import pytest
import json
from unittest.mock import AsyncMock, patch, MagicMock
from src.main import extract_research, ResearchResult, Citation


MOCK_LLM_RESPONSE = ResearchResult(
    company_name="Acme Corp",
    core_product_value="Cloud-based widget platform",
    target_audience=["developers", "startups"],
    citations=[
        Citation(source_url="https://acme.com/about", snippet="leading cloud widget platform")
    ],
)


@pytest.mark.asyncio
async def test_extract_research_returns_validated_result():
    """extract_research calls the LLM and returns a ResearchResult."""
    with patch("src.main._call_llm", new_callable=AsyncMock, return_value=MOCK_LLM_RESPONSE):
        result = await extract_research(
            html_content="<html><body>Acme Corp makes cloud widgets for developers</body></html>",
            source_url="https://acme.com/about",
            question="What does Acme Corp do?",
        )
    assert isinstance(result, ResearchResult)
    assert result.company_name == "Acme Corp"
    assert len(result.citations) == 1
    assert result.citations[0].source_url == "https://acme.com/about"


@pytest.mark.asyncio
async def test_extract_research_passes_context_to_llm():
    """The HTML content, URL, and question are passed to the LLM."""
    mock_llm = AsyncMock(return_value=MOCK_LLM_RESPONSE)
    with patch("src.main._call_llm", mock_llm):
        await extract_research(
            html_content="<html>test</html>",
            source_url="https://test.com",
            question="What does Test do?",
        )
    call_args = mock_llm.call_args
    prompt = call_args[0][0]  # first positional arg
    assert "https://test.com" in prompt
    assert "What does Test do?" in prompt
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_extraction.py -v
```

Expected: FAIL — `ImportError: cannot import name 'extract_research'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/main.py`:

```python
import os
from dotenv import load_dotenv

load_dotenv()

SYSTEM_PROMPT = """You are a research analyst. Extract structured company data from the provided web page content.
Rules:
- Only use information visible in the provided text. Do not infer or hallucinate.
- Every fact must be backed by a snippet from the source.
- If a field cannot be determined from the content, use "Unknown" for strings or an empty list for arrays."""


async def _call_llm(prompt: str) -> ResearchResult:
    """Call Google Gemini with structured output to extract research data.

    Uses google-genai SDK with Pydantic response schema.
    """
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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_extraction.py -v
```

Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_extraction.py
git commit -m "feat: add LLM structured extraction via Gemini"
```

---

### Task 7: End-to-End Pipeline + CLI Entry Point

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_pipeline.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_pipeline.py
import pytest
from unittest.mock import AsyncMock, patch
from src.main import run_research, ResearchResult, Citation, FetchResult


MOCK_FETCH = FetchResult(
    content="<html><body>Acme Corp builds cloud widgets for devs and CTOs</body></html>",
    method="fast_path",
    success=True,
)

MOCK_EXTRACTION = ResearchResult(
    company_name="Acme Corp",
    core_product_value="Cloud widgets",
    target_audience=["developers", "CTOs"],
    citations=[Citation(source_url="https://acme.com", snippet="cloud widgets for devs")],
)


@pytest.mark.asyncio
async def test_run_research_single_url():
    """Full pipeline: fetch → extract → return validated result."""
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=MOCK_FETCH),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=MOCK_EXTRACTION),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://acme.com"],
        )
    assert len(results) == 1
    assert results[0].company_name == "Acme Corp"


@pytest.mark.asyncio
async def test_run_research_multiple_urls():
    """Pipeline handles batch of URLs with concurrency."""
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=MOCK_FETCH),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=MOCK_EXTRACTION),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://a.com", "https://b.com", "https://c.com"],
        )
    assert len(results) == 3


@pytest.mark.asyncio
async def test_run_research_fetch_failure_skips():
    """If a fetch fails after retries, that URL is skipped with a warning."""
    fail_fetch = FetchResult(content="", method="unblocker", success=False)
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=fail_fetch),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://acme.com"],
        )
    assert len(results) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_pipeline.py -v
```

Expected: FAIL — `ImportError: cannot import name 'run_research'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/main.py`:

```python
import json


async def run_research(question: str, urls: list[str], max_concurrent: int = 3) -> list[ResearchResult]:
    """Full research pipeline: fetch all URLs → extract data → return validated results.

    Orchestrates the complete flow with bounded concurrency and retry logic.
    """
    semaphore = asyncio.Semaphore(max_concurrent)
    results: list[ResearchResult] = []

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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_pipeline.py -v
```

Expected: 3 passed

- [ ] **Step 5: Run ALL tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest -v
```

Expected: all tests pass (14 total across all test files)

- [ ] **Step 6: Commit**

```bash
git add events/2026-05-28-web-research-agents/src/main.py \
        events/2026-05-28-web-research-agents/tests/test_pipeline.py
git commit -m "feat: add end-to-end research pipeline with CLI entry point"
```

---

### Task 8: Smoke Test with Real URL (Manual)

**Files:** None — manual verification only.

- [ ] **Step 1: Set up .env with a real API key**

```bash
cd events/2026-05-28-web-research-agents
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY
```

- [ ] **Step 2: Run the agent against a real URL**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run python src/main.py
```

Expected: JSON output with company_name, core_product_value, target_audience, and citations. Check:
- Schema validates (no crash)
- Citations contain real snippets from the page
- Fast path or unblocker fallback logged appropriately

- [ ] **Step 3: Test with a URL that blocks (optional)**

Change the URL in `main()` to a site known to block scrapers and verify:
- Fast path logs a warning
- Unblocker fallback is triggered
- Pipeline still returns results (mock content from placeholder)

- [ ] **Step 4: Commit any tweaks**

```bash
git add -p events/2026-05-28-web-research-agents/src/main.py
git commit -m "fix: tune fetcher thresholds from smoke test"
```
