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
