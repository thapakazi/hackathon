# Build Night: Web Research Agents That Don't Break in Prod x HackerSquad

## Event Details

- **Date:** TBD (likely around May 28, 2026 — confirm on Luma)
- **Location:** 625 2nd St, San Francisco, CA 94107
- **Duration:** ~3 hours
- **Organizer:** Bright Data + Adam Chan
- **RSVP:** https://luma.com/7i14z253?tk=YYGwUY
- **Registered:** 233+ attendees

## What We're Building

A **deep-research agent** that returns structured, citation-backed JSON.

- **Input:** Company product/market questions
- **Output:** Schema-validated JSON with citations from multiple web sources
- **Testing:** Scale mode with concurrency, bounded retries, and basic metrics

## Production Failure Modes to Handle

- JavaScript-heavy pages (SPAs, dynamic content)
- Inconsistent results across sessions/geographies
- Rate limiting and blocks
- Retry logic failures
- Silent extraction errors

## Deliverables

A deployable agent (Node or Python) with:
- Multi-source retrieval
- Schema-first extraction validation
- Session controls
- Concurrency patterns
- Bounded retry/backoff logic
- Metrics output

Credits provided to keep running after the event.

## Target Audience

Advanced developers, AI engineers, full-stack devs, founders. Not beginner-friendly.

---

## Strategy & Preparation

### Pre-Hackathon TODO

- [ ] Decide stack: Node.js vs Python
- [ ] Familiarize with Bright Data APIs (web scraping, SERP, proxies)
- [ ] Set up local dev environment
- [ ] Review schema validation libraries (Zod for Node / Pydantic for Python)
- [ ] Study common web scraping anti-patterns and resilience patterns
- [ ] Prepare a boilerplate with retry/backoff logic
- [ ] Research existing deep-research agent architectures (e.g., LangChain, CrewAI patterns)

### Technical Prep

- [ ] Understand Bright Data's proxy/scraping infrastructure
- [ ] Review JSON schema validation best practices
- [ ] Study concurrency patterns (asyncio / worker pools)
- [ ] Prepare citation extraction strategies (URL + relevant snippet)

### Architecture Sketch

```
[User Query] -> [Query Planner] -> [Multi-Source Retriever]
                                        |
                    +-------------------+-------------------+
                    |                   |                   |
              [Source A]          [Source B]          [Source C]
              (via Bright Data)   (via Bright Data)  (via Bright Data)
                    |                   |                   |
                    +-------------------+-------------------+
                                        |
                                [Content Extractor]
                                        |
                                [Schema Validator]
                                        |
                            [Structured JSON Output]
                            (with citations & metrics)
```

### Key Differentiators to Aim For

1. **Robustness** — graceful degradation when sources fail
2. **Accuracy** — citation-backed claims, no hallucination
3. **Speed** — concurrent retrieval with smart timeouts
4. **Observability** — built-in metrics (latency, success rate, retry count)

## Notes

_Add notes during the hackathon here._
