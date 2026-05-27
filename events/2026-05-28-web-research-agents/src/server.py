"""FastAPI server for the research agent dashboard."""
import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, BackgroundTasks
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from src.main import run_research, _call_llm_claude_cli, _get_llm_backend, ResearchResult

app = FastAPI(title="Research Agent Dashboard")

# --- Job storage (in-memory) ---

@dataclass
class Job:
    job_id: str
    url: str
    question: str
    status: str = "running"
    steps: list = field(default_factory=list)
    result: dict | None = None
    created_at: float = field(default_factory=time.time)
    duration_ms: float | None = None
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)


jobs: dict[str, Job] = {}


# --- Request model ---

class ResearchRequest(BaseModel):
    url: str = ""
    question: str = "What is this company's core product and who is their target audience?"


# --- Routes ---

@app.get("/", response_class=HTMLResponse)
async def root():
    html_path = Path(__file__).parent / "static" / "dashboard.html"
    return HTMLResponse(html_path.read_text())


@app.get("/api/jobs")
async def list_jobs():
    return [
        {
            "job_id": j.job_id,
            "url": j.url,
            "question": j.question,
            "status": j.status,
            "step_count": len(j.steps),
            "duration_ms": j.duration_ms,
            "created_at": j.created_at,
        }
        for j in sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)
    ]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return {"error": "not found"}
    return {
        "job_id": job.job_id,
        "url": job.url,
        "question": job.question,
        "status": job.status,
        "steps": job.steps,
        "result": job.result,
        "created_at": job.created_at,
        "duration_ms": job.duration_ms,
    }


@app.post("/api/research")
async def create_research(req: ResearchRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())[:8]
    job = Job(job_id=job_id, url=req.url, question=req.question)
    jobs[job_id] = job
    background_tasks.add_task(_run_job, job)
    return {"job_id": job_id}


@app.get("/api/research/{job_id}/stream")
async def stream_events(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return {"error": "not found"}

    async def event_generator():
        # Send existing steps first (for reconnects)
        for step in job.steps:
            yield {"event": "step", "data": json.dumps(step)}
        # Stream new events
        while True:
            event = await job.queue.get()
            if event is None:
                break
            yield {"event": "step", "data": json.dumps(event)}

    return EventSourceResponse(event_generator())


# --- Chat with results ---

class ChatRequest(BaseModel):
    message: str
    job_id: str


@app.post("/api/chat")
async def chat_with_result(req: ChatRequest):
    """Ask a follow-up question about a job's research results."""
    job = jobs.get(req.job_id)
    if not job or not job.result:
        return {"error": "No results to chat about"}

    result_json = json.dumps(job.result, indent=2)
    prompt = (
        f"You are a helpful research assistant. The user is asking about research results.\n\n"
        f"Research results:\n{result_json}\n\n"
        f"User question: {req.message}\n\n"
        f"Answer based on the research results above. Be concise and specific. "
        f"If the answer isn't in the results, say so."
    )

    backend = _get_llm_backend()
    try:
        if backend == "openai":
            from openai import AsyncOpenAI
            import os
            client = AsyncOpenAI()
            response = await client.responses.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
                instructions="You are a concise research assistant. Answer based on provided research data.",
                input=prompt,
            )
            return {"reply": response.output_text}
        else:
            # Claude CLI fallback
            import asyncio, subprocess
            proc = await asyncio.create_subprocess_exec(
                "claude", "-p", prompt,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode != 0:
                return {"error": f"LLM failed: {stderr.decode()[:200]}"}
            return {"reply": stdout.decode().strip()}
    except Exception as e:
        return {"error": str(e)}


# --- Background job runner ---

async def _run_job(job: Job):
    """Run the research pipeline and push events to the job's queue."""
    async def emit(event: dict):
        job.steps.append(event)
        await job.queue.put(event)

    t0 = time.time()
    try:
        urls = [job.url] if job.url else None
        results = await run_research(
            question=job.question,
            urls=urls,
            event_callback=emit,
        )
        job.duration_ms = (time.time() - t0) * 1000
        if results:
            job.status = "completed"
            job.result = results[0].model_dump()
        else:
            job.status = "failed"
    except Exception as e:
        job.duration_ms = (time.time() - t0) * 1000
        job.status = "failed"
        await emit({"step": "job", "status": "failed", "detail": str(e), "duration_ms": job.duration_ms, "timestamp": time.time()})

    # Signal end of stream
    await job.queue.put(None)
