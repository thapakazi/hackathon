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
async def test_fast_path_403_escalates_to_playwright():
    """403 response triggers fallback to Playwright."""
    mock_403 = httpx.Response(
        403,
        text="Forbidden",
        request=httpx.Request("GET", "https://example.com"),
    )
    with (
        patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_403),
        patch("src.main.fetch_with_playwright", new_callable=AsyncMock, return_value="<html>rendered</html>"),
    ):
        result = await fetch_page_content("https://example.com")
    assert result.method == "playwright"
    assert result.success is True


@pytest.mark.asyncio
async def test_fast_path_short_content_escalates_to_playwright():
    """Suspiciously short HTML (JS placeholder) triggers Playwright fallback."""
    mock_short = httpx.Response(
        200,
        text="<html><div id='root'></div></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with (
        patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_short),
        patch("src.main.fetch_with_playwright", new_callable=AsyncMock, return_value="<html>rendered content here</html>"),
    ):
        result = await fetch_page_content("https://example.com")
    assert result.method == "playwright"
    assert result.success is True


@pytest.mark.asyncio
async def test_fast_path_429_escalates_to_playwright():
    """Rate limited response triggers Playwright fallback."""
    mock_429 = httpx.Response(
        429,
        text="Too Many Requests",
        request=httpx.Request("GET", "https://example.com"),
    )
    with (
        patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_429),
        patch("src.main.fetch_with_playwright", new_callable=AsyncMock, return_value="<html>rendered</html>"),
    ):
        result = await fetch_page_content("https://example.com")
    assert result.method == "playwright"
    assert result.success is True


@pytest.mark.asyncio
async def test_playwright_failure_escalates_to_browser_use():
    """When both httpx and Playwright fail, escalates to browser-use."""
    mock_403 = httpx.Response(
        403,
        text="Forbidden",
        request=httpx.Request("GET", "https://example.com"),
    )
    with (
        patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_403),
        patch("src.main.fetch_with_playwright", new_callable=AsyncMock, return_value=""),
        patch("src.main.fetch_with_browser_use", new_callable=AsyncMock, return_value="<html>browser-use content</html>"),
    ):
        result = await fetch_page_content("https://example.com")
    assert result.method == "browser_use"
    assert result.success is True


@pytest.mark.asyncio
async def test_all_tiers_fail():
    """When all tiers fail, returns empty result with success=False."""
    mock_403 = httpx.Response(
        403,
        text="Forbidden",
        request=httpx.Request("GET", "https://example.com"),
    )
    with (
        patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_403),
        patch("src.main.fetch_with_playwright", new_callable=AsyncMock, return_value=""),
        patch("src.main.fetch_with_browser_use", new_callable=AsyncMock, return_value=""),
    ):
        result = await fetch_page_content("https://example.com")
    assert result.method == "all_failed"
    assert result.success is False
