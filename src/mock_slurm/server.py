from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from .models import JobSubmit, JobSubmitResponse
from .scheduler import scheduler

app = FastAPI(title="Mock Slurm", version="1.0.0")

JOBS_DIR = Path("jobs")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/jobs", response_model=JobSubmitResponse)
def submit_job(req: JobSubmit) -> JobSubmitResponse:
    job_id = scheduler.submit(req)
    return JobSubmitResponse(job_id=job_id)


@app.get("/jobs")
def list_jobs() -> list[dict]:
    return [_record_to_dict(r) for r in scheduler.list_all()]


@app.get("/jobs/{job_id}")
def get_job(job_id: int) -> dict:
    record = scheduler.get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return _record_to_dict(record)


@app.get("/jobs/{job_id}/output")
def get_output(job_id: int) -> dict:
    path = JOBS_DIR / str(job_id) / "output.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Output not ready")
    return json.loads(path.read_text(encoding="utf-8"))


@app.delete("/jobs/{job_id}")
def cancel_job(job_id: int) -> dict:
    ok = scheduler.cancel(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return {"cancelled": True}


@app.get("/logs/{job_id}")
async def stream_logs(job_id: int) -> StreamingResponse:
    log_path = JOBS_DIR / str(job_id) / "steps.log"

    async def event_stream():
        pos = 0
        terminal = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"}
        while True:
            if log_path.exists():
                content = log_path.read_text(encoding="utf-8")
                if len(content) > pos:
                    for line in content[pos:].splitlines():
                        if line.strip():
                            yield f"data: {line}\n\n"
                    pos = len(content)
            record = scheduler.get(job_id)
            if record and record.state.value in terminal:
                yield "data: __done__\n\n"
                return
            await asyncio.sleep(0.3)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


def _record_to_dict(record) -> dict:
    return {
        "job_id": record.job_id,
        "state": record.state.value,
        "handler_path": record.handler_path,
        "device": record.device,
        "shots": record.shots,
        "submitted_at": record.submitted_at.isoformat(),
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "finished_at": record.finished_at.isoformat() if record.finished_at else None,
        "steps": [
            {
                "name": s.name,
                "state": s.state.value,
                "duration_s": s.duration_s,
                "error": s.error,
            }
            for s in record.steps
        ],
        "error": record.error,
    }
