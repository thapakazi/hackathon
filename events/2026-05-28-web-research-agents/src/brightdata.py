"""Bright Data API client — SERP search + Web Unlocker.

Adapted from https://github.com/itsajchan/bd-web-research-agents
Two APIs, one purpose: turn a question into LLM-ready evidence.

SERP API: question → ranked URLs (discovery)
Web Unlocker: URL → clean markdown (access)

Requires env vars:
  BRIGHT_DATA_API_TOKEN — Bearer token
  BRIGHT_DATA_SERP_ZONE — zone name for SERP
  BRIGHT_DATA_UNLOCKER_ZONE — zone name for Unlocker
  BRIGHT_DATA_COUNTRY — optional, defaults to "us"
"""
import json
import logging
import os
from typing import Any, Optional
from urllib.parse import quote_plus

import httpx

logger = logging.getLogger(__name__)

BRIGHT_DATA_REQUEST_URL = "https://api.brightdata.com/request"


class BrightDataConfigError(RuntimeError):
    pass


class BrightDataApiError(RuntimeError):
    pass


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise BrightDataConfigError(f"Missing required env var: {name}")
    return value


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_required_env('BRIGHT_DATA_API_TOKEN')}",
        "Content-Type": "application/json",
    }


def _trim_text(value: Any, max_chars: int) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n[truncated]"


def _unwrap_body_json(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("body"), str):
        try:
            return json.loads(data["body"])
        except json.JSONDecodeError:
            return data
    return data


def is_configured() -> bool:
    """Check if Bright Data SERP is configured."""
    return bool(
        os.getenv("BRIGHT_DATA_API_TOKEN")
        and os.getenv("BRIGHT_DATA_SERP_ZONE")
    )


def is_unlocker_configured() -> bool:
    """Check if Bright Data Web Unlocker is configured."""
    return bool(
        os.getenv("BRIGHT_DATA_API_TOKEN")
        and os.getenv("BRIGHT_DATA_UNLOCKER_ZONE")
    )


async def serp_search(
    query: str,
    country: Optional[str] = None,
    max_results: int = 5,
) -> dict[str, Any]:
    """Search Google via Bright Data SERP API. Returns ranked organic results."""
    token_country = country or os.getenv("BRIGHT_DATA_COUNTRY", "us")
    zone = _required_env("BRIGHT_DATA_SERP_ZONE")
    search_url = (
        f"https://www.google.com/search?q={quote_plus(query)}"
        f"&hl=en&gl={quote_plus(token_country)}"
    )
    payload = {
        "zone": zone,
        "url": search_url,
        "format": "json",
        "method": "GET",
        "country": token_country,
        "data_format": "parsed_light",
    }

    logger.info(f"[brightdata] SERP search: query={query!r} country={token_country}")
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(BRIGHT_DATA_REQUEST_URL, headers=_headers(), json=payload)
        logger.info(f"[brightdata] SERP response: status={response.status_code}")
        if not response.is_success:
            raise BrightDataApiError(f"SERP API {response.status_code}: {response.text[:200]}")
        data = _unwrap_body_json(response.json())

    organic = data.get("organic", [])
    results = []
    for item in organic[:max(1, min(max_results, 10))]:
        results.append({
            "title": item.get("title"),
            "url": item.get("link"),
            "description": item.get("description") or item.get("snippet"),
            "rank": item.get("rank"),
        })

    logger.info(f"[brightdata] SERP results: {len(results)} of {len(organic)} organic")
    return {"query": query, "country": token_country, "results": results}


async def unlock_url(
    url: str,
    country: Optional[str] = None,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Fetch a page via Bright Data Web Unlocker. Returns clean markdown."""
    token_country = country or os.getenv("BRIGHT_DATA_COUNTRY", "us")
    zone = _required_env("BRIGHT_DATA_UNLOCKER_ZONE")
    payload = {
        "zone": zone,
        "url": url,
        "format": "json",
        "method": "GET",
        "country": token_country,
        "data_format": "markdown",
    }

    logger.info(f"[brightdata] Unlocker: url={url} country={token_country}")
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(BRIGHT_DATA_REQUEST_URL, headers=_headers(), json=payload)
        logger.info(f"[brightdata] Unlocker response: status={response.status_code} url={url}")
        if not response.is_success:
            raise BrightDataApiError(f"Unlocker API {response.status_code}: {response.text[:200]}")
        data = response.json()

    body = data.get("body", data)
    content = _trim_text(body, max(1000, min(max_chars, 50000)))
    logger.info(f"[brightdata] Unlocked: url={url} chars={len(content)}")
    return {"url": url, "status_code": data.get("status_code"), "content": content}
