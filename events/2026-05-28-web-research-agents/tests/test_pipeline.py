import pytest
from unittest.mock import AsyncMock, patch
from src.main import run_research, ResearchResult, Citation, FetchResult


MOCK_FETCH = FetchResult(
    content="<html><body>Acme Corp builds cloud widgets for devs and CTOs</body></html>",
    method="fast_path",
    success=True,
)

MOCK_EXTRACTION = ResearchResult(
    company_name="Acme Corp",
    core_product_value="Cloud widgets",
    target_audience=["developers", "CTOs"],
    citations=[Citation(url="https://acme.com", quote_or_evidence="cloud widgets for devs")],
)


@pytest.mark.asyncio
async def test_run_research_single_url():
    """Full pipeline: fetch -> extract -> return validated result."""
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=MOCK_FETCH),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=MOCK_EXTRACTION),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://acme.com"],
        )
    assert len(results) == 1
    assert results[0].company_name == "Acme Corp"


@pytest.mark.asyncio
async def test_run_research_multiple_urls_merges():
    """Multiple URLs merge into one unified report."""
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=MOCK_FETCH),
        patch("src.main.extract_research", new_callable=AsyncMock, return_value=MOCK_EXTRACTION),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://a.com", "https://b.com", "https://c.com"],
        )
    assert len(results) == 1  # merged into one
    assert results[0].company_name == "Acme Corp"
    assert results[0].question == "What does Acme do?"


@pytest.mark.asyncio
async def test_run_research_fetch_failure_skips():
    """If a fetch fails after retries, that URL is skipped with a warning."""
    fail_fetch = FetchResult(content="", method="unblocker", success=False)
    with (
        patch("src.main.fetch_page_content", new_callable=AsyncMock, return_value=fail_fetch),
    ):
        results = await run_research(
            question="What does Acme do?",
            urls=["https://acme.com"],
        )
    assert len(results) == 0
