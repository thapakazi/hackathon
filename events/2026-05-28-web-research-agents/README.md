# Build Night: Web Research Agents That Don't Break in Prod x HackerSquad

## Event Details

- **Date:** TBD (likely around May 28, 2026 — confirm on Luma)
- **Location:** 625 2nd St, San Francisco, CA 94107
- **Duration:** ~3 hours
- **Organizer:** Bright Data + Adam Chan
- **RSVP:** https://luma.com/7i14z253?tk=YYGwUY
- **Registered:** 233+ attendees

## Quick Start

```bash
cd events/2026-05-28-web-research-agents
just install              # install core deps
just install-playwright   # add Playwright (JS rendering)
just test                 # run all 24 tests
just research https://stripe.com "What is Stripe's pricing?"
just --list               # see all commands
```

## What's Built (Pre-Hackathon PoC)

### Architecture

```
[User Query + URL]
     |
[3-Tier Fetcher]
     |-- Tier 1: httpx         (fast, free, static pages)
     |-- Tier 2: Playwright    (JS rendering, free, no LLM)
     |-- Tier 3: browser-use   (AI navigation, needs API key)
     |
     Bot wall detection (fake 200s: "please wait", captcha, etc.)
     |
[LLM Extraction]  ← claude CLI (free) or Gemini (API key)
     |
[Pydantic Validation]
     |
[Structured JSON + Citations]
```

### Components Done

| Component | Status | Details |
|---|---|---|
| **Pydantic schemas** | Done | `Citation` + `ResearchResult` models, strict validation |
| **3-tier fetcher** | Done | httpx → Playwright → browser-use fallback chain |
| **Bot wall detection** | Done | Catches fake 200s (Reddit, Cloudflare, etc.) |
| **Retry + backoff** | Done | Exponential backoff, 3 attempts, 2s→4s, bounded |
| **Concurrency** | Done | `asyncio.Semaphore(3)`, thundering herd protection |
| **LLM extraction** | Done | Multi-backend: `claude_cli` (free) or `gemini` |
| **CLI** | Done | `just research <url> "question"` |
| **Justfile** | Done | 15 recipes for test/run/install |
| **Tests** | Done | 24 tests across 7 test files |

### Configuration (`.env`)

```bash
LLM_BACKEND=auto          # "auto", "gemini", or "claude_cli"
GOOGLE_API_KEY=            # only for gemini backend
PLAYWRIGHT_HEADLESS=true   # "false" to see the browser
```

### What's Remaining (for hackathon)

| Feature | Effort | Impact | Notes |
|---|---|---|---|
| **Query planner** | ~30 min | High | Auto-decompose question into sub-queries + URLs |
| **Dashboard** | ~30 min | High | SSE + HTML live pipeline visualization (differentiator) |
| **Metrics output** | ~15 min | Medium | Latency, success rate, retry counts per job |
| **Bright Data plugin** | ~15 min | Medium | Swap in when they hand out creds |
| **Session/geo controls** | ~15 min | Medium | Proxy zone pinning via Bright Data |
| **Quality gate** | ~20 min | Medium | Semantic content validation beyond bot walls |

### Production Failure Modes Coverage

| Failure Mode | Status | How |
|---|---|---|
| JS-heavy pages | Covered | Playwright Tier 2 fallback |
| Bot walls / verification pages | Covered | Pattern detection → escalate to Playwright |
| Rate limiting (403/429) | Covered | Detect + escalate + exponential backoff |
| Blocks at volume | Covered | Bounded semaphore (max 3 concurrent) |
| Bad retry behavior | Covered | Bounded retries, exponential backoff, budget limit |
| Silent extraction breakage | Partial | Pydantic validates schema; semantic checks TBD |
| No observability | Not yet | Metrics + dashboard planned |
| Inconsistent results (geo/session) | Not yet | Needs Bright Data session/geo controls |

## Notes

_Add notes during the hackathon here._
