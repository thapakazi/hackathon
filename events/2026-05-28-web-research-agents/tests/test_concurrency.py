import pytest
import asyncio
import time
from unittest.mock import AsyncMock, patch
from src.main import batch_fetch, FetchResult


@pytest.mark.asyncio
async def test_batch_fetch_returns_all_results():
    """batch_fetch processes all URLs and returns results for each."""
    mock_result = FetchResult(content="ok", method="fast_path", success=True)
    with patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=mock_result):
        urls = ["https://a.com", "https://b.com", "https://c.com"]
        results = await batch_fetch(urls, max_concurrent=3)
    assert len(results) == 3
    assert all(r.success for r in results)


@pytest.mark.asyncio
async def test_batch_fetch_respects_concurrency_limit():
    """No more than max_concurrent fetches run at the same time."""
    active = 0
    max_active = 0

    original_fetch = None

    async def tracking_fetch(url):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        active -= 1
        from src.main import FetchResult
        return FetchResult(content="ok", method="fast_path", success=True)

    import src.main
    original_fetch = src.main.fetch_page_content
    src.main.fetch_page_content = tracking_fetch
    try:
        urls = [f"https://{i}.com" for i in range(10)]
        await batch_fetch(urls, max_concurrent=3)
        assert max_active <= 3
    finally:
        src.main.fetch_page_content = original_fetch
