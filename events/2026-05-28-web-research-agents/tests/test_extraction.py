import pytest
import json
from unittest.mock import AsyncMock, patch, MagicMock
from src.main import extract_research, ResearchResult, Citation


MOCK_LLM_RESPONSE = ResearchResult(
    company_name="Acme Corp",
    core_product_value="Cloud-based widget platform",
    target_audience=["developers", "startups"],
    citations=[
        Citation(url="https://acme.com/about", quote_or_evidence="leading cloud widget platform")
    ],
)


@pytest.mark.asyncio
async def test_extract_research_returns_validated_result():
    """extract_research calls the LLM and returns a ResearchResult."""
    with patch("src.main._call_llm", new_callable=AsyncMock, return_value=MOCK_LLM_RESPONSE):
        result = await extract_research(
            html_content="<html><body>Acme Corp makes cloud widgets for developers</body></html>",
            source_url="https://acme.com/about",
            question="What does Acme Corp do?",
        )
    assert isinstance(result, ResearchResult)
    assert result.company_name == "Acme Corp"
    assert len(result.citations) == 1
    assert result.citations[0].source_url == "https://acme.com/about"


@pytest.mark.asyncio
async def test_extract_research_passes_context_to_llm():
    """The HTML content, URL, and question are passed to the LLM."""
    mock_llm = AsyncMock(return_value=MOCK_LLM_RESPONSE)
    with patch("src.main._call_llm", mock_llm):
        await extract_research(
            html_content="<html>test</html>",
            source_url="https://test.com",
            question="What does Test do?",
        )
    call_args = mock_llm.call_args
    prompt = call_args[0][0]  # first positional arg
    assert "https://test.com" in prompt
    assert "What does Test do?" in prompt
