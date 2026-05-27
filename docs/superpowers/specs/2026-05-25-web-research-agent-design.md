# Deep Research Agent — Design Spec

**Hackathon:** Build Night: Web Research Agents That Don't Break in Prod x HackerSquad
**Date:** TBD (around May 28, 2026)
**Location:** 625 2nd St, San Francisco, CA 94107
**Duration:** ~3 hours
**Stack:** Python, asyncio, Pydantic, Claude API, FastAPI, pluggable scrapers

## Goal

Build a production-grade deep-research agent that takes a company/market question and returns structured, citation-backed JSON — handling all the failure modes that kill agents in prod.

## Input / Output

**Input:** Natural language question about a company's product or market.

```
"What is Stripe's pricing strategy compared to Adyen and Square?"
```

**Output:** Schema-validated JSON with citations and operational metrics.

```json
{
  "query": "What is Stripe's pricing strategy compared to...",
  "findings": [
    {
      "claim": "Stripe charges 2.9% + 30¢ per successful card charge",
      "sources": [
        {
          "url": "https://stripe.com/pricing",
          "excerpt": "2.9% + 30¢ per successful card charge",
          "fetch_method": "fast_path",
          "latency_ms": 320
        }
      ],
      "confidence": "high"
    }
  ],
  "summary": "...",
  "metadata": {
    "sources_consulted": 8,
    "sources_succeeded": 6,
    "sources_failed": 2,
    "failure_reasons": ["timeout", "consent_wall_detected"],
    "total_latency_ms": 4200,
    "retries_total": 3,
    "cost_estimate_usd": 0.02
  }
}
```

The schema is a starting point — we expect to iterate on it during the hackathon based on what's available and what the judges emphasize.

## Architecture

```
[User Query]
     |
[FastAPI Server] ---- SSE ----> [Dashboard (single HTML page)]
     |
[Query Planner] — Claude decomposes into 3-5 targeted sub-queries
     |
[Queue + Rate Limiter] — asyncio.Semaphore + token bucket, configurable RPS
     |
[Scraper Plugin Manager] — selects + chains scrapers based on config & fallback rules
     |
     |  ┌─────────────────────────────────────────────┐
     |  │         Pluggable Scraper Backends           │
     |  │                                              │
     |  │  [httpx]        — fast, lightweight, free    │
     |  │  [Bright Data]  — proxy, SERP, geo controls  │
     |  │  [browser-use]  — AI-driven browser agent    │
     |  │  [Playwright]   — headless browser, reliable │
     |  │  [Firecrawl]    — managed scraping API       │
     |  │  [Crawl4AI]     — open-source LLM scraping   │
     |  │  [... custom]   — implement ScraperPlugin    │
     |  └─────────────────────────────────────────────┘
     |
[Content Quality Gate] — detect consent walls, A/B noise, skeleton HTML
     |
[Extractor] — Claude extracts claims with citations from raw content
     |
[Schema Validator] — Pydantic shape validation + semantic sanity checks
     |
[Structured Logger] — per-step trace with cost/latency/outcome
     |
[JSON Output + Metrics]
```

## Scraper Plugin System

The retrieval layer is **plug-and-play**. Every scraper backend implements a common interface:

```python
class ScraperPlugin(ABC):
    name: str
    tier: str  # "fast" or "browser" — determines fallback ordering

    async def scrape(self, url: str, options: ScrapeOptions) -> ScrapeResult:
        """Fetch content from URL. Returns raw HTML/text + metadata."""
        ...

    async def health_check(self) -> bool:
        """Can this plugin operate right now? (keys configured, service up)"""
        ...
```

**`ScrapeResult`** is a standard envelope every plugin returns:

```python
@dataclass
class ScrapeResult:
    url: str
    content: str              # extracted text/HTML
    status: str               # "success" | "degraded" | "failed"
    fetch_method: str         # plugin name
    latency_ms: int
    metadata: dict            # plugin-specific extras (proxy zone, session id, etc.)
```

### Available Plugins

| Plugin | Tier | Cost | Best For | Needs API Key |
|--------|------|------|----------|---------------|
| `httpx` | fast | Free | Static pages, APIs, server-rendered sites | No |
| `bright_data` | fast + browser | Paid | Geo-pinning, anti-bot bypass, SERP, session control | Yes |
| `browser_use` | browser | Free* | JS-heavy pages, AI-driven interaction (clicks, scrolls) | No (uses local browser) |
| `playwright` | browser | Free | JS-heavy pages, reliable headless scraping | No |
| `firecrawl` | fast | Paid | Managed scraping, auto-extraction | Yes |
| `crawl4ai` | fast + browser | Free | LLM-optimized scraping, markdown output | No |

*browser-use requires a local browser install

### Fallback Chain

The plugin manager runs a configurable **fallback chain**:

```yaml
# config: scraper chain
scrapers:
  - name: httpx           # try cheap/fast first
    tier: fast
  - name: bright_data     # proxy fallback if httpx gets blocked
    tier: fast
  - name: browser_use     # full browser if JS detected
    tier: browser
```

1. Try the first `fast` tier plugin
2. If content fails quality gate (JS placeholders, blocked, empty) → try next fast plugin
3. If all fast plugins fail → escalate to `browser` tier
4. If browser tier fails → mark source as failed, move on

Each step in the chain is logged with why the previous one was skipped.

### Adding a New Plugin

Drop a file in `agent/scrapers/`, implement `ScraperPlugin`, register it:

```python
# agent/scrapers/my_scraper.py
class MyScraperPlugin(ScraperPlugin):
    name = "my_scraper"
    tier = "fast"

    async def scrape(self, url, options):
        # your logic
        return ScrapeResult(...)

    async def health_check(self):
        return True
```

No other code changes needed — the plugin manager auto-discovers registered scrapers.

## Components

### 1. FastAPI Server (`main.py`)

- `POST /research` — accepts a query, kicks off the agent pipeline, returns job ID
- `GET /research/{job_id}` — returns final results
- `GET /research/{job_id}/stream` — SSE endpoint streaming step-by-step progress
- `GET /dashboard` — serves the single-page HTML dashboard

### 2. Query Planner (`agent/planner.py`)

- Takes user question, calls Claude to decompose into 3-5 search sub-queries
- Each sub-query targets a different angle (pricing page, comparison articles, analyst reports, etc.)
- Returns a list of `SearchTask` objects with query string + expected source type

### 3. Rate Limiter + Queue (`agent/rate_limiter.py`)

- `asyncio.Semaphore` for max concurrent requests (configurable, default 5)
- Token bucket for RPS limiting (default 10 rps, adjustable)
- Prevents thundering herd — tasks are queued and released at controlled rate
- Each task tracks queue wait time in metrics

### 4. Scraper Plugin Manager (`agent/scraper_manager.py`)

Orchestrates the fallback chain across pluggable scraper backends.

- Loads configured plugins, runs `health_check()` at startup to skip unconfigured ones
- For each URL, walks the fallback chain: fast tier first, browser tier on JS/block detection
- Each plugin returns a standardized `ScrapeResult` — the manager doesn't care about internals
- Logs every attempt with plugin name, outcome, and why it escalated

**Retry logic (per plugin attempt):**
- Max 3 retries per source per plugin (configurable)
- Exponential backoff: 1s, 2s, 4s
- Bounded total retry budget per job to prevent runaway costs
- Each retry logged with reason

### 4a. Scraper Plugins (`agent/scrapers/`)

Each plugin is a self-contained file implementing `ScraperPlugin`:

- `httpx_plugin.py` — plain HTTP fetch, always available, zero cost
- `bright_data_plugin.py` — proxy/SERP/browser via Bright Data APIs, geo + session controls
- `browser_use_plugin.py` — AI-driven browser agent for complex JS pages
- `playwright_plugin.py` — headless Chromium for reliable JS rendering
- `firecrawl_plugin.py` — managed scraping API with auto-extraction
- `crawl4ai_plugin.py` — open-source LLM-optimized scraper

We'll start the hackathon with `httpx` + `bright_data` (since they're the sponsor), and add `browser_use` or `playwright` as the browser-tier fallback. Other plugins are ready to drop in.

### 5. Content Quality Gate (`agent/quality_gate.py`)

Catches bad content before it poisons extraction:
- **Consent wall detection:** page is mostly cookie/privacy text
- **Login wall detection:** page requires authentication
- **A/B variant noise:** content differs significantly from expected (length heuristics)
- **Empty/placeholder detection:** content below minimum useful threshold
- Returns a quality verdict: `pass`, `degraded` (usable but noisy), or `reject`

### 6. Extractor (`agent/extractor.py`)

- Sends scraped content + original sub-query to Claude
- Prompt instructs Claude to extract factual claims with supporting excerpts
- Each claim must have a verbatim excerpt from the source as citation
- Claude returns structured data matching the `Finding` schema
- If content is `degraded`, Claude is told to be extra conservative

### 7. Schema Validator (`agent/validator.py`)

**Shape validation (Pydantic):**
- `ResearchResult`, `Finding`, `Source`, `Metadata` models
- Enforces required fields, types, constraints (e.g., confidence in ["high", "medium", "low"])

**Semantic sanity checks:**
- Findings with zero sources are rejected
- Excerpts must be non-empty and reasonably short (< 500 chars)
- Duplicate claims are deduplicated
- Confidence score must be justified (high = 2+ sources, medium = 1 source, low = degraded source)

### 8. Metrics + Logger (`agent/metrics.py`, `agent/logger.py`)

**Metrics tracked per job:**
- Total latency (end to end)
- Per-source latency (fetch + extraction)
- Fast path vs browser fallback ratio
- Retry count + reasons
- Success/failure/degraded counts
- Estimated cost (API calls + Bright Data credits)

**Structured logger:**
- Every pipeline step emits a structured log event
- Events include: timestamp, step name, input summary, output summary, duration, outcome
- Events are streamed via SSE to the dashboard
- Also written to stdout as JSON lines for CLI usage

### 9. Dashboard (`static/dashboard.html`)

Single HTML file, no build step, no npm. Served by FastAPI at `/dashboard`.

**What it shows:**
- Active and recent jobs listed
- For each job: step-by-step pipeline visualization (planner → retriever → quality gate → extractor → validator)
- Each step shows: status (pending/running/pass/fail), latency, retry count
- Per-source breakdown: URL, fetch method (fast/browser), quality verdict, outcome
- Aggregate metrics: success rate, avg latency, cost estimate
- Auto-updates via SSE — no polling

**Tech:**
- Vanilla HTML + CSS + JS (~150-200 lines)
- SSE via `EventSource` API
- Minimal CSS grid layout, color-coded status (green/yellow/red)
- No external dependencies

## Configuration (`config.py`)

```python
# API Keys (only needed for plugins you use)
CLAUDE_API_KEY = env("CLAUDE_API_KEY")
BRIGHT_DATA_API_KEY = env("BRIGHT_DATA_API_KEY", default=None)
FIRECRAWL_API_KEY = env("FIRECRAWL_API_KEY", default=None)

# Rate limiting
MAX_CONCURRENT_REQUESTS = 5
MAX_RPS = 10

# Retry
MAX_RETRIES_PER_SOURCE = 3
RETRY_BACKOFF_BASE = 1.0  # seconds
TOTAL_RETRY_BUDGET = 15   # max total retries per job

# Timeouts
REQUEST_TIMEOUT = 30       # seconds per fast-tier request
BROWSER_TIMEOUT = 60       # seconds per browser-tier request

# Quality gate
MIN_CONTENT_LENGTH = 200   # chars, below this = suspect

# Scraper chain (ordered)
SCRAPER_CHAIN = [
    {"name": "httpx", "tier": "fast"},
    {"name": "bright_data", "tier": "fast"},
    {"name": "browser_use", "tier": "browser"},
]
```

## Project Structure

```
events/2026-05-28-web-research-agents/
  src/
    agent/
      __init__.py
      planner.py            # Query decomposition via LLM
      scraper_manager.py    # Plugin manager + fallback chain
      scrapers/
        __init__.py
        base.py             # ScraperPlugin ABC + ScrapeResult
        httpx_plugin.py     # Plain HTTP fetch
        bright_data_plugin.py
        browser_use_plugin.py
        playwright_plugin.py
        firecrawl_plugin.py
        crawl4ai_plugin.py
      quality_gate.py       # Detect bad content before extraction
      extractor.py          # LLM-powered claim + citation extraction
      validator.py          # Pydantic schemas + semantic checks
      rate_limiter.py       # Semaphore + token bucket
      metrics.py            # Counters, latency, cost tracking
      logger.py             # Structured per-step event logging + SSE
    static/
      dashboard.html        # Single-page live dashboard
    main.py                 # FastAPI server + CLI entrypoint
    config.py               # Environment-based configuration
    requirements.txt
    .env.example
  docs/
    architecture.md         # This spec (for reference during hackathon)
```

## Dependencies

**Core (always installed):**
```
fastapi
uvicorn
httpx
pydantic
anthropic
sse-starlette
python-dotenv
```

**Optional (per scraper plugin):**
```
browser-use        # for browser_use plugin
playwright         # for playwright plugin
firecrawl-py       # for firecrawl plugin
crawl4ai           # for crawl4ai plugin
```

Intentionally minimal core. Scraper plugins declare their own deps — only install what you use.

## Hackathon Time Budget (3 hours)

| Phase | Time | What |
|-------|------|------|
| Setup | 15 min | Env, API keys, Bright Data creds, project scaffold |
| Core pipeline | 60 min | Planner + retriever + extractor + validator |
| Prod hardening | 45 min | Rate limiter, retry logic, quality gate, 2-tier fetch |
| Dashboard | 30 min | SSE streaming + HTML dashboard |
| Metrics + polish | 15 min | Metrics output, structured logging |
| Testing + demo prep | 15 min | End-to-end test, prepare demo query |

## What Success Looks Like

1. Live demo: type a question, see the dashboard light up step-by-step, get back validated JSON with citations
2. Show resilience: a source fails, dashboard shows the retry + fallback, final output still works
3. Show metrics: success rate, latency breakdown, cost per query visible on dashboard
4. Code is clean, readable, and deployable — not a hackathon mess
