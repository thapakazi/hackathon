# tests/test_browser_fallback.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.main import fetch_with_playwright, fetch_with_browser_use


@pytest.mark.asyncio
async def test_playwright_returns_empty_when_not_installed():
    """When playwright is not installed, returns empty string."""
    with patch.dict("sys.modules", {"playwright": None, "playwright.async_api": None}):
        import importlib
        import src.main
        importlib.reload(src.main)
        result = await src.main.fetch_with_playwright("https://example.com")
        assert result == ""
        importlib.reload(src.main)


@pytest.mark.asyncio
async def test_browser_use_returns_empty_without_api_key():
    """When no GOOGLE_API_KEY is set, browser-use returns empty string."""
    with patch.dict("os.environ", {"GOOGLE_API_KEY": ""}, clear=False):
        result = await fetch_with_browser_use("https://example.com")
    assert result == ""


@pytest.mark.asyncio
async def test_browser_use_returns_empty_when_not_installed():
    """When browser-use is not installed, returns empty string."""
    with patch.dict("sys.modules", {"browser_use": None, "langchain_google_genai": None}):
        import importlib
        import src.main
        importlib.reload(src.main)
        result = await src.main.fetch_with_browser_use("https://example.com")
        assert result == ""
        importlib.reload(src.main)
