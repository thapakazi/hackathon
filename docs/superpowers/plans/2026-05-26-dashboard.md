# Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a live two-panel web dashboard with form submission, SSE-streamed step progress, and job history to the research agent.

**Architecture:** FastAPI server (`server.py`) manages jobs and streams events via SSE. Pipeline functions in `main.py` gain an optional `event_callback` parameter to emit step events. A single `dashboard.html` file renders the two-panel UI with vanilla JS.

**Tech Stack:** FastAPI, sse-starlette, uvicorn, vanilla HTML/CSS/JS

---

## File Structure

```
events/2026-05-28-web-research-agents/
  src/
    main.py              # Modified: add event_callback to pipeline functions
    server.py            # NEW: FastAPI app with SSE
    static/
      dashboard.html     # NEW: two-panel dashboard UI
  tests/
    test_events.py       # NEW: event callback tests
    test_server.py       # NEW: API endpoint tests
  pyproject.toml         # Modified: add fastapi, uvicorn, sse-starlette
  justfile               # Modified: add serve/dashboard recipes
```

---

### Task 1: Add Dependencies

**Files:**
- Modify: `events/2026-05-28-web-research-agents/pyproject.toml`

- [ ] **Step 1: Add server deps to pyproject.toml**

Replace the `dependencies` list in `pyproject.toml` with:

```toml
dependencies = [
    "httpx>=0.27",
    "pydantic>=2.0",
    "google-genai>=1.0",
    "python-dotenv>=1.0",
    "fastapi>=0.115",
    "uvicorn>=0.34",
    "sse-starlette>=2.0",
]
```

- [ ] **Step 2: Install**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv pip install -e ".[dev]"
```

Expected: all packages install, including fastapi, uvicorn, sse-starlette.

- [ ] **Step 3: Verify imports work**

Run:
```bash
uv run python -c "from fastapi import FastAPI; from sse_starlette.sse import EventSourceResponse; print('OK')"
```

Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "chore: add fastapi, uvicorn, sse-starlette deps for dashboard"
```

---

### Task 2: Add Event Callback to Pipeline

**Files:**
- Modify: `events/2026-05-28-web-research-agents/src/main.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_events.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_events.py
import pytest
import time
from unittest.mock import AsyncMock, patch
from src.main import fetch_page_content, extract_research, run_research, FetchResult, ResearchResult, Citation
import httpx


@pytest.mark.asyncio
async def test_fetch_emits_events():
    """fetch_page_content calls event_callback with step events."""
    callback = AsyncMock()
    mock_response = httpx.Response(
        200,
        text="<html><body>" + "x" * 500 + "</body></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        result = await fetch_page_content("https://example.com", event_callback=callback)

    assert result.method == "fast_path"
    # Should have emitted at least: fetch_tier1 started, fetch_tier1 success
    calls = [c.args[0] for c in callback.call_args_list]
    steps = [c["step"] for c in calls]
    assert "fetch_tier1" in steps
    statuses = [c["status"] for c in calls if c["step"] == "fetch_tier1"]
    assert "started" in statuses
    assert "success" in statuses


@pytest.mark.asyncio
async def test_fetch_no_callback_still_works():
    """fetch_page_content works without callback (CLI mode)."""
    mock_response = httpx.Response(
        200,
        text="<html><body>" + "x" * 500 + "</body></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        result = await fetch_page_content("https://example.com")
    assert result.method == "fast_path"
    assert result.success is True


@pytest.mark.asyncio
async def test_extract_emits_events():
    """extract_research calls event_callback with llm_extract events."""
    callback = AsyncMock()
    mock_result = ResearchResult(
        company_name="Test",
        core_product_value="Widgets",
        target_audience=["devs"],
        citations=[Citation(source_url="https://test.com", snippet="test")],
    )
    with patch("src.main._call_llm", new_callable=AsyncMock, return_value=mock_result):
        result = await extract_research(
            html_content="<html>test</html>",
            source_url="https://test.com",
            question="What?",
            event_callback=callback,
        )

    calls = [c.args[0] for c in callback.call_args_list]
    steps = [c["step"] for c in calls]
    assert "llm_extract" in steps
    assert "validation" in steps


@pytest.mark.asyncio
async def test_run_research_emits_job_events():
    """run_research emits job completed event at the end."""
    callback = AsyncMock()
    mock_fetch = FetchResult(content="<html>test</html>", method="fast_path", success=True)
    mock_result = ResearchResult(
        company_name="Test",
        core_product_value="Widgets",
        target_audience=["devs"],
        citations=[Citation(source_url="https://test.com", snippet="test")],
    )
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=mock_fetch),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=mock_result),
    ):
        results = await run_research("What?", ["https://test.com"], event_callback=callback)

    assert len(results) == 1
    calls = [c.args[0] for c in callback.call_args_list]
    job_events = [c for c in calls if c["step"] == "job"]
    assert len(job_events) == 1
    assert job_events[0]["status"] == "completed"
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_events.py -v
```

Expected: FAIL — `TypeError: fetch_page_content() got an unexpected keyword argument 'event_callback'`

- [ ] **Step 3: Add emit helper and update fetch_page_content**

In `src/main.py`, add a helper function after the `_is_bot_wall` function (around line 41):

```python
import time
from typing import Callable, Awaitable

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
```

Then update `fetch_page_content` signature and body. Change:

```python
async def fetch_page_content(url: str) -> FetchResult:
```

to:

```python
async def fetch_page_content(url: str, event_callback: EventCallback = None) -> FetchResult:
```

Add event emissions inside `fetch_page_content`:

- At the start of Tier 1: `await _emit(event_callback, "fetch_tier1", "started", f"httpx GET {url}")`
- After successful fast path: `await _emit(event_callback, "fetch_tier1", "success", f"{resp.status_code} OK, {len(resp.text)} chars", duration_ms)` (compute `duration_ms` using `time.time()` before and after the request)
- On 403/429: `await _emit(event_callback, "fetch_tier1", "escalated", f"{resp.status_code}")`
- On short content: `await _emit(event_callback, "fetch_tier1", "escalated", f"content too short ({len(resp.text)} chars)")`
- On bot wall: `await _emit(event_callback, "bot_check", "detected", "bot wall pattern matched")`
- Before Tier 2: `await _emit(event_callback, "fetch_tier2", "started", f"Playwright {url}")`
- After Tier 2 success: `await _emit(event_callback, "fetch_tier2", "success", f"{len(content)} chars")`
- Before Tier 3: `await _emit(event_callback, "fetch_tier3", "started", f"browser-use {url}")`
- After Tier 3 success/fail: emit accordingly

Here's the full updated `fetch_page_content`:

```python
async def fetch_page_content(url: str, event_callback: EventCallback = None) -> FetchResult:
    """Three-tier fetcher: httpx → Playwright → browser-use."""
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
```

- [ ] **Step 4: Update extract_research with event_callback**

Change signature:

```python
async def extract_research(html_content: str, source_url: str, question: str, event_callback: EventCallback = None) -> ResearchResult:
```

Add events:

```python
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
```

- [ ] **Step 5: Update run_research with event_callback**

Change signature:

```python
async def run_research(question: str, urls: list[str], max_concurrent: int = 3, event_callback: EventCallback = None) -> list[ResearchResult]:
```

Thread the callback through and emit job events:

```python
async def run_research(question: str, urls: list[str], max_concurrent: int = 3, event_callback: EventCallback = None) -> list[ResearchResult]:
    """Full research pipeline: fetch all URLs -> extract data -> return validated results."""
    semaphore = asyncio.Semaphore(max_concurrent)
    job_t0 = time.time()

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
    results = [r for r in raw_results if r is not None]

    elapsed = (time.time() - job_t0) * 1000
    status = "completed" if results else "failed"
    await _emit(event_callback, "job", status, f"{len(results)} results, {elapsed:.0f}ms", elapsed)
    return results
```

- [ ] **Step 6: Run all tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest -v
```

Expected: all tests pass — both new event tests AND existing tests (existing tests don't pass event_callback so they use the default `None`).

- [ ] **Step 7: Commit**

```bash
git add src/main.py tests/test_events.py
git commit -m "feat: add event_callback to pipeline for dashboard streaming"
```

---

### Task 3: FastAPI Server

**Files:**
- Create: `events/2026-05-28-web-research-agents/src/server.py`
- Create: `events/2026-05-28-web-research-agents/tests/test_server.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_server.py
import pytest
from httpx import AsyncClient, ASGITransport
from src.server import app


@pytest.mark.asyncio
async def test_root_serves_dashboard():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/")
    assert resp.status_code == 200
    assert "Research Agent Dashboard" in resp.text


@pytest.mark.asyncio
async def test_list_jobs_empty():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/jobs")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_create_job():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/research", json={
            "url": "https://example.com",
            "question": "What is this?",
        })
    assert resp.status_code == 200
    data = resp.json()
    assert "job_id" in data


@pytest.mark.asyncio
async def test_get_job_detail():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create a job
        resp = await client.post("/api/research", json={
            "url": "https://example.com",
            "question": "What?",
        })
        job_id = resp.json()["job_id"]

        # Get its detail
        resp = await client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == job_id
    assert data["url"] == "https://example.com"
    assert data["status"] in ("running", "completed", "failed")
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_server.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'src.server'`

- [ ] **Step 3: Create the server**

```python
# src/server.py
"""FastAPI server for the research agent dashboard."""
import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, BackgroundTasks
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from src.main import run_research

app = FastAPI(title="Research Agent Dashboard")

# --- Job storage (in-memory) ---

@dataclass
class Job:
    job_id: str
    url: str
    question: str
    status: str = "running"
    steps: list = field(default_factory=list)
    result: dict | None = None
    created_at: float = field(default_factory=time.time)
    duration_ms: float | None = None
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)


jobs: dict[str, Job] = {}


# --- Request model ---

class ResearchRequest(BaseModel):
    url: str
    question: str = "What is this company's core product and who is their target audience?"


# --- Routes ---

@app.get("/", response_class=HTMLResponse)
async def root():
    html_path = Path(__file__).parent / "static" / "dashboard.html"
    return HTMLResponse(html_path.read_text())


@app.get("/api/jobs")
async def list_jobs():
    return [
        {
            "job_id": j.job_id,
            "url": j.url,
            "question": j.question,
            "status": j.status,
            "step_count": len(j.steps),
            "duration_ms": j.duration_ms,
            "created_at": j.created_at,
        }
        for j in sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)
    ]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return {"error": "not found"}, 404
    return {
        "job_id": job.job_id,
        "url": job.url,
        "question": job.question,
        "status": job.status,
        "steps": job.steps,
        "result": job.result,
        "created_at": job.created_at,
        "duration_ms": job.duration_ms,
    }


@app.post("/api/research")
async def create_research(req: ResearchRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())[:8]
    job = Job(job_id=job_id, url=req.url, question=req.question)
    jobs[job_id] = job
    background_tasks.add_task(_run_job, job)
    return {"job_id": job_id}


@app.get("/api/research/{job_id}/stream")
async def stream_events(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return {"error": "not found"}, 404

    async def event_generator():
        # Send existing steps first (for reconnects)
        for step in job.steps:
            yield {"event": "step", "data": json.dumps(step)}
        # Stream new events
        while True:
            event = await job.queue.get()
            if event is None:
                break
            yield {"event": "step", "data": json.dumps(event)}

    return EventSourceResponse(event_generator())


# --- Background job runner ---

async def _run_job(job: Job):
    """Run the research pipeline and push events to the job's queue."""
    async def emit(event: dict):
        job.steps.append(event)
        await job.queue.put(event)

    t0 = time.time()
    try:
        results = await run_research(
            question=job.question,
            urls=[job.url],
            event_callback=emit,
        )
        job.duration_ms = (time.time() - t0) * 1000
        if results:
            job.status = "completed"
            job.result = results[0].model_dump()
        else:
            job.status = "failed"
    except Exception as e:
        job.duration_ms = (time.time() - t0) * 1000
        job.status = "failed"
        await emit({"step": "job", "status": "failed", "detail": str(e), "duration_ms": job.duration_ms, "timestamp": time.time()})

    # Signal end of stream
    await job.queue.put(None)
```

- [ ] **Step 4: Create placeholder dashboard.html**

```bash
mkdir -p events/2026-05-28-web-research-agents/src/static
```

```html
<!-- src/static/dashboard.html -->
<!DOCTYPE html>
<html><head><title>Research Agent Dashboard</title></head>
<body><h1>Research Agent Dashboard</h1><p>Coming soon...</p></body>
</html>
```

- [ ] **Step 5: Run tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest tests/test_server.py -v
```

Expected: 4 passed

- [ ] **Step 6: Run ALL tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest -v
```

Expected: all pass

- [ ] **Step 7: Commit**

```bash
git add src/server.py src/static/dashboard.html tests/test_server.py
git commit -m "feat: add FastAPI server with job management and SSE streaming"
```

---

### Task 4: Dashboard HTML

**Files:**
- Replace: `events/2026-05-28-web-research-agents/src/static/dashboard.html`

- [ ] **Step 1: Write the full dashboard HTML**

This is a single file with embedded CSS and JS. Two-panel layout: sidebar history + main view. Form at top, steps below, collapsible JSON result.

Write this to `src/static/dashboard.html`:

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Research Agent Dashboard</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: -apple-system, 'Segoe UI', monospace; background: #0d1117; color: #c9d1d9; display: flex; height: 100vh; }

  /* Sidebar */
  .sidebar { width: 240px; background: #010409; border-right: 1px solid #30363d; display: flex; flex-direction: column; }
  .sidebar-header { padding: 16px; font-size: 12px; color: #8b949e; text-transform: uppercase; letter-spacing: 1px; border-bottom: 1px solid #30363d; }
  .sidebar-list { flex: 1; overflow-y: auto; }
  .sidebar-item { padding: 10px 16px; cursor: pointer; border-left: 3px solid transparent; border-bottom: 1px solid #21262d; }
  .sidebar-item:hover { background: #161b22; }
  .sidebar-item.active { background: #161b22; border-left-color: #58a6ff; }
  .sidebar-item .domain { font-size: 13px; }
  .sidebar-item .meta { font-size: 11px; color: #8b949e; margin-top: 2px; }
  .status-icon { margin-right: 6px; }
  .status-running { color: #d29922; }
  .status-completed { color: #3fb950; }
  .status-failed { color: #f85149; }

  /* Main */
  .main { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
  .main-header { padding: 16px; border-bottom: 1px solid #30363d; font-size: 14px; font-weight: 600; }

  /* Form */
  .form { display: flex; gap: 8px; padding: 16px; border-bottom: 1px solid #30363d; }
  .form input { flex: 1; padding: 8px 12px; background: #0d1117; border: 1px solid #30363d; border-radius: 6px; color: #c9d1d9; font-size: 13px; }
  .form input:focus { outline: none; border-color: #58a6ff; }
  .form button { padding: 8px 20px; background: #238636; border: 1px solid #2ea043; border-radius: 6px; color: #fff; font-size: 13px; cursor: pointer; white-space: nowrap; }
  .form button:hover { background: #2ea043; }
  .form button:disabled { opacity: 0.5; cursor: not-allowed; }

  /* Content */
  .content { flex: 1; overflow-y: auto; padding: 16px; }
  .empty-state { color: #8b949e; text-align: center; margin-top: 80px; }

  /* Steps */
  .job-title { font-size: 14px; color: #58a6ff; margin-bottom: 12px; }
  .step { display: flex; align-items: center; padding: 8px 10px; margin: 4px 0; border-radius: 6px; font-size: 12px; }
  .step.success { background: #0d1b12; color: #3fb950; }
  .step.running { background: #1c1a0e; color: #d29922; }
  .step.pending { background: #161b22; color: #8b949e; }
  .step.failed { background: #1b0d0d; color: #f85149; }
  .step.escalated { background: #1b1a0d; color: #d29922; }
  .step-icon { width: 20px; text-align: center; margin-right: 8px; }
  .step-name { font-weight: 600; margin-right: 8px; min-width: 100px; }
  .step-detail { flex: 1; color: #8b949e; }
  .step-time { color: #8b949e; margin-left: 8px; }

  /* Result */
  .result-toggle { color: #58a6ff; cursor: pointer; margin-top: 16px; font-size: 13px; user-select: none; }
  .result-json { background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 12px; margin-top: 8px; font-size: 11px; white-space: pre-wrap; word-break: break-word; overflow-x: auto; display: none; }
  .result-json.open { display: block; }
</style>
</head>
<body>

<div class="sidebar">
  <div class="sidebar-header">Runs</div>
  <div class="sidebar-list" id="sidebar-list"></div>
</div>

<div class="main">
  <div class="main-header">Research Agent Dashboard</div>
  <div class="form">
    <input type="text" id="url-input" placeholder="https://stripe.com">
    <input type="text" id="question-input" placeholder="What is this company's core product?" value="What is this company's core product and who is their target audience?">
    <button id="submit-btn" onclick="submitResearch()">Research</button>
  </div>
  <div class="content" id="content">
    <div class="empty-state">Submit a URL to start researching</div>
  </div>
</div>

<script>
let activeJobId = null;
let eventSource = null;
let jobsCache = {};

async function submitResearch() {
  const url = document.getElementById('url-input').value.trim();
  const question = document.getElementById('question-input').value.trim();
  if (!url) return;

  const btn = document.getElementById('submit-btn');
  btn.disabled = true;

  const resp = await fetch('/api/research', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({url, question}),
  });
  const data = await resp.json();

  btn.disabled = false;
  document.getElementById('url-input').value = '';

  jobsCache[data.job_id] = {job_id: data.job_id, url, question, status: 'running', steps: [], result: null, duration_ms: null};
  selectJob(data.job_id);
  renderSidebar();
  startStream(data.job_id);
}

function startStream(jobId) {
  if (eventSource) eventSource.close();
  eventSource = new EventSource(`/api/research/${jobId}/stream`);
  eventSource.addEventListener('step', (e) => {
    const event = JSON.parse(e.data);
    const job = jobsCache[jobId];
    if (job) {
      job.steps.push(event);
      if (event.step === 'job') {
        job.status = event.status;
        job.duration_ms = event.duration_ms;
        eventSource.close();
        fetchJobResult(jobId);
      }
      renderSidebar();
      if (activeJobId === jobId) renderJob(job);
    }
  });
  eventSource.onerror = () => { eventSource.close(); };
}

async function fetchJobResult(jobId) {
  const resp = await fetch(`/api/jobs/${jobId}`);
  const data = await resp.json();
  if (jobsCache[jobId]) {
    jobsCache[jobId].result = data.result;
    jobsCache[jobId].status = data.status;
    jobsCache[jobId].duration_ms = data.duration_ms;
    if (activeJobId === jobId) renderJob(jobsCache[jobId]);
    renderSidebar();
  }
}

function selectJob(jobId) {
  activeJobId = jobId;
  const job = jobsCache[jobId];
  if (job) renderJob(job);
  renderSidebar();
}

function renderSidebar() {
  const list = document.getElementById('sidebar-list');
  const sorted = Object.values(jobsCache).sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
  list.innerHTML = sorted.map(j => {
    const icon = j.status === 'running' ? '⟳' : j.status === 'completed' ? '✓' : '✗';
    const cls = `status-${j.status}`;
    const domain = j.url.replace(/^https?:\/\//, '').split('/')[0];
    const dur = j.duration_ms ? `${(j.duration_ms/1000).toFixed(1)}s` : '...';
    const active = j.job_id === activeJobId ? 'active' : '';
    return `<div class="sidebar-item ${active}" onclick="selectJob('${j.job_id}')">
      <div class="domain"><span class="status-icon ${cls}">${icon}</span>${domain}</div>
      <div class="meta">${dur}</div>
    </div>`;
  }).join('');
}

function renderJob(job) {
  const content = document.getElementById('content');
  const domain = job.url.replace(/^https?:\/\//, '').split('/')[0];

  let stepsHtml = job.steps
    .filter(s => s.step !== 'job')
    .map(s => {
      let cls = s.status === 'success' || s.status === 'passed' || s.status === 'clean' ? 'success'
        : s.status === 'started' ? 'running'
        : s.status === 'escalated' || s.status === 'detected' ? 'escalated'
        : s.status === 'failed' ? 'failed' : 'pending';
      let icon = cls === 'success' ? '✓' : cls === 'running' ? '⟳' : cls === 'escalated' ? '↗' : cls === 'failed' ? '✗' : '○';
      let dur = s.duration_ms ? `${(s.duration_ms/1000).toFixed(1)}s` : '';
      return `<div class="step ${cls}">
        <div class="step-icon">${icon}</div>
        <div class="step-name">${s.step}</div>
        <div class="step-detail">${s.detail || s.status}</div>
        <div class="step-time">${dur}</div>
      </div>`;
    }).join('');

  let resultHtml = '';
  if (job.result) {
    resultHtml = `
      <div class="result-toggle" onclick="this.nextElementSibling.classList.toggle('open')">▶ Result JSON</div>
      <div class="result-json">${JSON.stringify(job.result, null, 2)}</div>`;
  }

  content.innerHTML = `
    <div class="job-title">${domain} — "${job.question}"</div>
    ${stepsHtml}
    ${resultHtml}`;
}

// Load existing jobs on page load
(async () => {
  const resp = await fetch('/api/jobs');
  const data = await resp.json();
  data.forEach(j => {
    jobsCache[j.job_id] = {...j, steps: [], result: null};
  });
  renderSidebar();
})();
</script>
</body>
</html>
```

- [ ] **Step 2: Verify the dashboard serves**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run uvicorn src.server:app --port 8000 &
sleep 2
curl -s http://localhost:8000/ | head -5
kill %1
```

Expected: HTML output starting with `<!DOCTYPE html>` containing "Research Agent Dashboard"

- [ ] **Step 3: Run ALL tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest -v
```

Expected: all pass (the `test_root_serves_dashboard` test checks for "Research Agent Dashboard" in the HTML)

- [ ] **Step 4: Commit**

```bash
git add src/static/dashboard.html
git commit -m "feat: add two-panel dashboard UI with SSE streaming"
```

---

### Task 5: Justfile Recipes + Smoke Test

**Files:**
- Modify: `events/2026-05-28-web-research-agents/justfile`

- [ ] **Step 1: Add serve and dashboard recipes to justfile**

Add at the end of the justfile:

```
# Start the dashboard server
serve port="8000":
    uv run uvicorn src.server:app --reload --port {{port}}

# Open dashboard in browser and start server
dashboard port="8000":
    open http://localhost:{{port}} && uv run uvicorn src.server:app --reload --port {{port}}
```

- [ ] **Step 2: Run all tests**

Run:
```bash
cd events/2026-05-28-web-research-agents && uv run pytest -v
```

Expected: all pass

- [ ] **Step 3: Smoke test the dashboard**

Run:
```bash
just serve
```

Then in browser: open `http://localhost:8000`, submit a URL (e.g., `https://marphalabs.com`), watch the steps stream in.

Expected:
- Form submits, sidebar shows new running job
- Steps appear one by one (fetch_tier1 started → success, llm_extract started → success, validation passed, job completed)
- Result JSON appears and is expandable
- Job in sidebar updates to green checkmark

- [ ] **Step 4: Commit**

```bash
git add justfile
git commit -m "chore: add serve and dashboard justfile recipes"
```
