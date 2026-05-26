import pytest
from unittest.mock import AsyncMock, patch
from src.main import retry_with_backoff


@pytest.mark.asyncio
async def test_retry_succeeds_first_try():
    fn = AsyncMock(return_value="ok")
    result = await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert result == "ok"
    assert fn.call_count == 1


@pytest.mark.asyncio
async def test_retry_succeeds_after_failures():
    fn = AsyncMock(side_effect=[Exception("fail"), Exception("fail"), "ok"])
    result = await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert result == "ok"
    assert fn.call_count == 3


@pytest.mark.asyncio
async def test_retry_exhausted_raises():
    fn = AsyncMock(side_effect=Exception("always fails"))
    with pytest.raises(Exception, match="always fails"):
        await retry_with_backoff(fn, max_retries=3, base_delay=0.01)
    assert fn.call_count == 3
