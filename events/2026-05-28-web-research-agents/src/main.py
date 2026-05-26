"""
Web Research Agent PoC
Accepts a company research question + URL, fetches page content,
extracts structured data via LLM, returns schema-validated JSON with citations.
"""
from pydantic import BaseModel


class Citation(BaseModel):
    source_url: str
    snippet: str


class ResearchResult(BaseModel):
    company_name: str
    core_product_value: str
    target_audience: list[str]
    citations: list[Citation]
