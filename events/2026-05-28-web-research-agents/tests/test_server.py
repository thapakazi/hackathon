# tests/test_server.py
import pytest
from httpx import AsyncClient, ASGITransport
from src.server import app, jobs


@pytest.fixture(autouse=True)
def clear_jobs():
    """Clear job storage between tests."""
    jobs.clear()
    yield
    jobs.clear()


@pytest.mark.asyncio
async def test_root_serves_dashboard():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/")
    assert resp.status_code == 200
    assert "Research Agent Dashboard" in resp.text


@pytest.mark.asyncio
async def test_list_jobs_empty():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/jobs")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_create_job():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/research", json={
            "url": "https://example.com",
            "question": "What is this?",
        })
    assert resp.status_code == 200
    data = resp.json()
    assert "job_id" in data


@pytest.mark.asyncio
async def test_get_job_detail():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/research", json={
            "url": "https://example.com",
            "question": "What?",
        })
        job_id = resp.json()["job_id"]

        resp = await client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == job_id
    assert data["url"] == "https://example.com"
    assert data["status"] in ("running", "completed", "failed")
