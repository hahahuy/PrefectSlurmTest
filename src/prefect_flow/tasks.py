from __future__ import annotations

import asyncio
import os
from typing import Any

from prefect import task

from .slurm_client import SlurmClient

SLURM_URL = os.getenv("SLURM_URL", "http://localhost:8001")


@task(name="setup-job")
def setup_job(
    handler_path: str,
    payload: Any,
    device: str = "aer_simulator",
    shots: int = 1024,
) -> dict:
    """Validate inputs before submission."""
    if not os.path.isfile(handler_path):
        raise FileNotFoundError(f"Handler not found: {handler_path}")
    if not isinstance(payload, dict):
        raise TypeError(f"Payload must be a dict, got {type(payload).__name__}")
    return {
        "handler_path": handler_path,
        "payload": payload,
        "device": device,
        "shots": shots,
    }


@task(name="submit-job", retries=3, retry_delay_seconds=2)
async def submit_job(
    job_def: dict,
    client: SlurmClient | None = None,
) -> int:
    """POST to Mock Slurm; returns integer job_id."""
    c = client or SlurmClient(SLURM_URL)
    return await c.submit_job(
        handler_path=job_def["handler_path"],
        payload=job_def["payload"],
        device=job_def.get("device", "aer_simulator"),
        shots=job_def.get("shots", 1024),
    )


@task(name="poll-status", retries=5, retry_delay_seconds=1)
async def poll_status(
    job_id: int,
    client: SlurmClient | None = None,
    poll_interval: float = 2.0,
    max_poll_seconds: float = 300.0,
) -> str:
    """Poll until terminal state; return final state string."""
    c = client or SlurmClient(SLURM_URL)
    terminal = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"}
    elapsed = 0.0
    attempt = 0

    while elapsed < max_poll_seconds:
        status = await c.get_job_status(job_id)
        state = status["state"]
        if state in terminal:
            if state == "FAILED":
                raise RuntimeError(
                    f"Job {job_id} FAILED: {status.get('error', 'unknown error')}"
                )
            if state == "CANCELLED":
                raise RuntimeError(f"Job {job_id} was CANCELLED")
            return state
        sleep_time = min(poll_interval * (2 ** attempt), 60.0)
        await asyncio.sleep(sleep_time)
        elapsed += sleep_time
        attempt += 1

    raise TimeoutError(
        f"Job {job_id} did not complete within {max_poll_seconds}s"
    )


@task(name="collect-result")
async def collect_result(
    job_id: int,
    client: SlurmClient | None = None,
) -> dict:
    """Fetch output.json from Mock Slurm."""
    c = client or SlurmClient(SLURM_URL)
    return await c.get_output(job_id)


@task(name="cancel-job")
async def cancel_job(
    job_id: int,
    client: SlurmClient | None = None,
) -> dict:
    """Send DELETE /jobs/{id} to Mock Slurm."""
    c = client or SlurmClient(SLURM_URL)
    return await c.cancel_job(job_id)
