import pytest
from pydantic import ValidationError
from src.main import Citation, ResearchResult


def test_citation_valid():
    c = Citation(source_url="https://example.com", snippet="some text")
    assert c.source_url == "https://example.com"
    assert c.snippet == "some text"


def test_citation_missing_fields():
    with pytest.raises(ValidationError):
        Citation()


def test_research_result_valid():
    result = ResearchResult(
        company_name="Acme Corp",
        core_product_value="Cloud widgets for enterprise",
        target_audience=["developers", "CTOs"],
        citations=[
            Citation(source_url="https://acme.com", snippet="cloud widgets")
        ],
    )
    assert result.company_name == "Acme Corp"
    assert len(result.citations) == 1
    assert len(result.target_audience) == 2


def test_research_result_empty_citations():
    result = ResearchResult(
        company_name="Acme",
        core_product_value="widgets",
        target_audience=["devs"],
        citations=[],
    )
    assert result.citations == []


def test_research_result_missing_required():
    with pytest.raises(ValidationError):
        ResearchResult(company_name="Acme")
