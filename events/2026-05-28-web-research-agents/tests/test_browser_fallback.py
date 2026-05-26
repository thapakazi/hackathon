# tests/test_browser_fallback.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.main import fetch_with_unblocker


@pytest.mark.asyncio
async def test_unblocker_falls_back_to_mock_without_browser_use():
    """When browser-use is not installed, returns mock content."""
    with patch.dict("sys.modules", {"browser_use": None, "langchain_google_genai": None}):
        # Force reimport to trigger ImportError path
        import importlib
        import src.main
        importlib.reload(src.main)
        result = await src.main.fetch_with_unblocker("https://example.com")
        assert "Mock Unblocker Result" in result or "simulated content" in result
        # Reload back to normal
        importlib.reload(src.main)


@pytest.mark.asyncio
async def test_unblocker_returns_content_on_success():
    """When browser-use succeeds, returns the extracted content."""
    mock_result = MagicMock()
    mock_result.final_result.return_value = "Acme Corp makes widgets for developers"

    mock_browser = MagicMock()
    mock_browser.close = AsyncMock()

    mock_agent = MagicMock()
    mock_agent.run = AsyncMock(return_value=mock_result)

    with (
        patch("src.main.Agent", return_value=mock_agent) if hasattr(__import__("src.main"), "Agent") else patch.dict("sys.modules", {}),
    ):
        # We need to mock the imports inside the function
        mock_browser_use = MagicMock()
        mock_browser_use.Agent = MagicMock(return_value=mock_agent)
        mock_browser_use.Browser = MagicMock(return_value=mock_browser)

        mock_langchain = MagicMock()
        mock_langchain.ChatGoogleGenerativeAI = MagicMock()

        with patch.dict("sys.modules", {
            "browser_use": mock_browser_use,
            "langchain_google_genai": mock_langchain,
        }):
            import importlib
            import src.main
            importlib.reload(src.main)
            result = await src.main.fetch_with_unblocker("https://example.com")
            assert "Acme Corp makes widgets" in result
            importlib.reload(src.main)
