import pytest
from pydantic import ValidationError
from src.main import Citation, ResearchClaim, ResearchResult


def test_citation_valid():
    c = Citation(url="https://example.com", quote_or_evidence="some text")
    assert c.url == "https://example.com"
    assert c.quote_or_evidence == "some text"
    # Backward compat properties
    assert c.source_url == "https://example.com"
    assert c.snippet == "some text"


def test_citation_missing_url():
    with pytest.raises(ValidationError):
        Citation()


def test_research_claim():
    claim = ResearchClaim(
        claim="Stripe charges 2.9%",
        confidence="high",
        citations=[Citation(url="https://stripe.com", quote_or_evidence="2.9% + 30¢")],
    )
    assert claim.confidence == "high"
    assert len(claim.citations) == 1


def test_research_result_rich():
    result = ResearchResult(
        question="What does Acme do?",
        answer="Acme builds cloud widgets",
        company_name="Acme Corp",
        core_product_value="Cloud widgets for enterprise",
        target_audience=["developers", "CTOs"],
        key_findings=[
            ResearchClaim(
                claim="Acme targets enterprise",
                confidence="high",
                citations=[Citation(url="https://acme.com", quote_or_evidence="enterprise cloud")],
            ),
        ],
        open_questions=["What is their pricing?"],
        sources_consulted=[Citation(url="https://acme.com", title="Acme Homepage")],
    )
    assert result.company_name == "Acme Corp"
    assert len(result.key_findings) == 1
    assert result.key_findings[0].confidence == "high"
    assert len(result.open_questions) == 1


def test_research_result_minimal():
    """All fields have defaults — minimal construction works."""
    result = ResearchResult()
    assert result.company_name == ""
    assert result.key_findings == []
    assert result.citations == []


def test_research_result_backward_compat():
    """Old-style construction still works."""
    result = ResearchResult(
        company_name="Acme",
        core_product_value="widgets",
        target_audience=["devs"],
        citations=[Citation(url="https://acme.com", quote_or_evidence="cloud widgets")],
    )
    assert len(result.citations) == 1
