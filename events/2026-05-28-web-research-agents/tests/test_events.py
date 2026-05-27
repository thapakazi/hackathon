# tests/test_events.py
import pytest
import time
from unittest.mock import AsyncMock, patch
from src.main import fetch_page_content, extract_research, run_research, FetchResult, ResearchResult, Citation
import httpx


@pytest.mark.asyncio
async def test_fetch_emits_events():
    """fetch_page_content calls event_callback with step events."""
    callback = AsyncMock()
    mock_response = httpx.Response(
        200,
        text="<html><body>" + "x" * 500 + "</body></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        result = await fetch_page_content("https://example.com", event_callback=callback)

    assert result.method == "fast_path"
    calls = [c.args[0] for c in callback.call_args_list]
    steps = [c["step"] for c in calls]
    assert "fetch_tier1" in steps
    statuses = [c["status"] for c in calls if c["step"] == "fetch_tier1"]
    assert "started" in statuses
    assert "success" in statuses


@pytest.mark.asyncio
async def test_fetch_no_callback_still_works():
    """fetch_page_content works without callback (CLI mode)."""
    mock_response = httpx.Response(
        200,
        text="<html><body>" + "x" * 500 + "</body></html>",
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("src.main.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        result = await fetch_page_content("https://example.com")
    assert result.method == "fast_path"
    assert result.success is True


@pytest.mark.asyncio
async def test_extract_emits_events():
    """extract_research calls event_callback with llm_extract events."""
    callback = AsyncMock()
    mock_result = ResearchResult(
        company_name="Test",
        core_product_value="Widgets",
        target_audience=["devs"],
        citations=[Citation(url="https://test.com", quote_or_evidence="test")],
    )
    with patch("src.main._call_llm", new_callable=AsyncMock, return_value=mock_result):
        result = await extract_research(
            html_content="<html>test</html>",
            source_url="https://test.com",
            question="What?",
            event_callback=callback,
        )

    calls = [c.args[0] for c in callback.call_args_list]
    steps = [c["step"] for c in calls]
    assert "llm_extract" in steps
    assert "validation" in steps


@pytest.mark.asyncio
async def test_run_research_emits_job_events():
    """run_research emits job completed event at the end."""
    callback = AsyncMock()
    mock_fetch = FetchResult(content="<html>test</html>", method="fast_path", success=True)
    mock_result = ResearchResult(
        company_name="Test",
        core_product_value="Widgets",
        target_audience=["devs"],
        citations=[Citation(url="https://test.com", quote_or_evidence="test")],
    )
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=mock_fetch),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=mock_result),
    ):
        results = await run_research("What?", ["https://test.com"], event_callback=callback)

    assert len(results) == 1
    calls = [c.args[0] for c in callback.call_args_list]
    job_events = [c for c in calls if c["step"] == "job"]
    assert len(job_events) == 1
    assert job_events[0]["status"] == "completed"
