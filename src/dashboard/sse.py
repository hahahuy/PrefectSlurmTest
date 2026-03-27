from __future__ import annotations

import asyncio
from pathlib import Path

JOBS_DIR = Path("jobs")


async def tail_steps_log(job_id: int, slurm_base_url: str = "http://localhost:8001"):
    """
    Async generator yielding SSE-formatted strings by tailing jobs/{id}/steps.log.
    Sends `data: __done__` and stops when the job reaches a terminal state.
    Yields SSE format: "data: <line>\\n\\n"
    """
    import httpx

    log_path = JOBS_DIR / str(job_id) / "steps.log"
    terminal = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"}
    pos = 0

    while True:
        # Stream any new log lines
        if log_path.exists():
            content = log_path.read_text(encoding="utf-8")
            if len(content) > pos:
                for line in content[pos:].splitlines():
                    if line.strip():
                        yield f"data: {line}\n\n"
                pos = len(content)

        # Check job terminal state
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"{slurm_base_url}/jobs/{job_id}", timeout=3.0
                )
                if resp.status_code == 200:
                    state = resp.json().get("state", "")
                    if state in terminal:
                        yield "data: __done__\n\n"
                        return
        except Exception:
            pass  # Slurm may not be reachable yet; keep retrying

        await asyncio.sleep(0.3)
