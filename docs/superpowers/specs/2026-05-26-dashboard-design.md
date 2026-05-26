# Dashboard — Design Spec

**Feature:** Live two-panel dashboard for the web research agent with form submission, step-by-step progress streaming, and job history.

## Goal

Add a web UI that lets you submit research queries, watch the pipeline execute step-by-step in real time (like GitHub Actions), and browse results from past runs.

## Architecture

```
Browser (dashboard.html)
  |
  |-- POST /api/research {url, question}  →  returns {job_id}
  |-- GET  /api/research/{job_id}/stream  →  SSE stream of step events
  |-- GET  /api/jobs                      →  list all jobs (history)
  |-- GET  /                              →  serves dashboard.html
  |
FastAPI (server.py)
  |
  |-- JobManager (in-memory dict of jobs)
  |-- run_research(callback=emit_event)  →  existing pipeline
  |-- asyncio.Queue per job for SSE
```

## Components

### 1. Server (`src/server.py`)

FastAPI app, ~100-150 lines. Runs with `uvicorn`.

**Routes:**

- `GET /` — serves `src/static/dashboard.html` as a static file
- `POST /api/research` — accepts JSON `{"url": "...", "question": "..."}`, creates a job, starts the pipeline in a background task, returns `{"job_id": "..."}` immediately
- `GET /api/research/{job_id}/stream` — SSE endpoint. Streams events from the job's `asyncio.Queue` until the job completes. Each event is a JSON object (see Event Format below).
- `GET /api/jobs` — returns list of all jobs: `[{job_id, url, question, status, step_count, duration_ms, created_at}]`
- `GET /api/jobs/{job_id}` — returns full job detail including steps and result

**Job storage:**

In-memory dict. No persistence across restarts (acceptable for a hackathon PoC).

```python
jobs: dict[str, Job] = {}

@dataclass
class Job:
    job_id: str
    url: str
    question: str
    status: str          # "running" | "completed" | "failed"
    steps: list[dict]    # list of step events
    result: dict | None  # ResearchResult as dict, or None
    created_at: float    # time.time()
    duration_ms: float | None
    queue: asyncio.Queue # SSE events pushed here
```

### 2. Event Callback System (changes to `src/main.py`)

Add an optional `event_callback` parameter to pipeline functions. When provided, each step emits structured events. When `None`, behavior is unchanged (CLI mode).

**Callback signature:**

```python
async def event_callback(event: dict) -> None:
    """Called by pipeline steps to report progress."""
    ...
```

**Functions that get the callback parameter:**

- `run_research(question, urls, max_concurrent, event_callback=None)`
- `fetch_page_content(url, event_callback=None)`
- `extract_research(html_content, source_url, question, event_callback=None)`

The callback is threaded through: `run_research` passes it to `fetch_page_content` and `extract_research`.

**Event format:**

```json
{
  "step": "fetch_tier1",
  "status": "started",
  "detail": "httpx GET https://stripe.com",
  "duration_ms": null,
  "timestamp": 1779833000.123
}
```

```json
{
  "step": "fetch_tier1",
  "status": "success",
  "detail": "200 OK, 45231 chars, fast_path",
  "duration_ms": 412,
  "timestamp": 1779833000.535
}
```

**Pipeline steps and their events:**

| Step Name | Status Values | Detail |
|---|---|---|
| `fetch_tier1` | started, success, escalated | HTTP status, content length, or reason for escalation |
| `fetch_tier2` | started, success, escalated, skipped | Playwright result or why skipped |
| `fetch_tier3` | started, success, failed, skipped | browser-use result or why skipped/failed |
| `bot_check` | clean, detected | Which pattern matched (if detected) |
| `llm_extract` | started, success, failed | Backend used, duration, or error |
| `validation` | passed, failed | Field count, citation count, or validation errors |
| `job` | completed, failed | Final summary with total duration |

### 3. Dashboard (`src/static/dashboard.html`)

Single HTML file, vanilla JS + CSS, no external dependencies. Dark theme.

**Layout:**

```
┌──────────────────────────────────────────────────┐
│  Research Agent Dashboard                         │
├────────────┬─────────────────────────────────────┤
│            │                                     │
│  RUNS      │  [URL input] [Question input] [Go]  │
│            │                                     │
│  ⟳ stripe  │  stripe.com — "pricing strategy"     │
│  ✓ marpha  │                                     │
│  ✗ reddit  │  ✓ httpx fetch — 200 OK (0.4s)      │
│            │  ✓ Bot wall check — clean            │
│            │  ⟳ LLM extraction — running...       │
│            │  ○ Validation — pending              │
│            │                                     │
│            │  ▼ Result JSON                       │
│            │  { "company_name": "Stripe", ... }   │
│            │                                     │
└────────────┴─────────────────────────────────────┘
```

**Sidebar (left, ~220px):**
- Header: "RUNS"
- List of jobs, newest first
- Each item shows: status icon (⟳/✓/✗), domain name, duration
- Active/selected job highlighted with left border accent
- Click to select and show in main panel

**Main panel (right):**
- Form at top: URL input, question input, "Research" button
- Below form: selected job's step-by-step progress
- Each step is a row: status icon + name + detail + duration
- Step colors: green (success), yellow (running), gray (pending), red (failed)
- Below steps: collapsible "Result JSON" section with formatted JSON
- When a new job is submitted, it auto-selects and streams live

**Real-time updates:**
- On form submit: POST to `/api/research`, get `job_id`, open `EventSource` to `/api/research/{job_id}/stream`
- Each SSE event updates the step list in real time
- On `job:completed` event, close the stream, show the result
- Sidebar updates as jobs start/complete

**Styling:**
- Dark theme: `#0d1117` background, `#c9d1d9` text
- GitHub-inspired color scheme for status indicators
- Monospace font for steps and JSON
- No external CSS frameworks

## Files

```
src/
  server.py              # FastAPI app (~100-150 lines)
  static/
    dashboard.html       # Single HTML file (~200-250 lines)
  main.py                # Modified: add event_callback parameter
```

## Dependencies

Add to pyproject.toml core deps:
```
sse-starlette>=2.0
```

FastAPI and uvicorn are already installed (pulled in by other deps). If not, add them.

## Justfile Additions

```
# Start the dashboard server
serve:
    uv run uvicorn src.server:app --reload --port 8000

# Open dashboard in browser and start server
dashboard:
    open http://localhost:8000 && uv run uvicorn src.server:app --reload --port 8000
```

## What's Out of Scope

- Persistent storage (jobs lost on restart — fine for PoC)
- Authentication
- CLI-triggered jobs showing in dashboard (future: CLI can POST to the server)
- Multiple URLs per job (current: one URL per submission)
- Cancel/abort running jobs
