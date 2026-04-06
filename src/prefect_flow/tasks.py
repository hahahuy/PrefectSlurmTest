# src/prefect_flow/tasks.py
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Optional

from prefect import task

from .slurm_client import SlurmClient

SLURM_URL = os.getenv("SLURM_URL", "http://localhost:8001")


@task(name="setup-job")
def setup_job(
    handler_path: str = "",
    payload: Any = None,
    device: str = "aer_simulator",
    shots: int = 1024,
    ir_payload: Optional[str] = None,
    cargo_toml: Optional[str] = None,
) -> dict:
    """Validate inputs before submission.

    Either handler_path (existing handler file) or ir_payload (pre-ingested QASM3)
    must be supplied.
    """
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise TypeError(f"Payload must be a dict, got {type(payload).__name__}")
    if not handler_path and ir_payload is None:
        raise ValueError("setup_job requires either 'handler_path' or 'ir_payload'")
    if handler_path and not os.path.isfile(handler_path):
        raise FileNotFoundError(f"Handler not found: {handler_path}")
    return {
        "handler_path": handler_path,
        "payload": payload,
        "device": device,
        "shots": shots,
        "ir_payload": ir_payload,
        "cargo_toml": cargo_toml,
    }


@task(name="ingest-job")
def ingest_job(
    source_path: str,
    payload: dict,
    shots: int = 1024,
    cargo_toml: Optional[str] = None,
) -> dict:
    """Run the ingestion pipeline on *source_path* and return a job_def dict
    containing the normalised QASM3 in 'ir_payload'.

    Args:
        source_path:  Path to the quantum source file (.py/.cpp/.cu/.rs/.qasm).
        payload:      Variational params or other job-level metadata.
        shots:        Number of simulation shots.
        cargo_toml:   Path to Cargo.toml for Rust/roqoqo sources.

    Returns:
        A job_def dict ready for `submit_job`.
    """
    from src.ingestion.pipeline import ingest

    cargo_path = Path(cargo_toml) if cargo_toml else None
    spec = ingest(
        source_path=Path(source_path),
        payload=payload,
        shots=shots,
        cargo_toml=cargo_path,
    )
    return {
        "handler_path": "",
        "payload": spec.payload,
        "device": "aer_simulator",
        "shots": spec.shots,
        "ir_payload": spec.qasm3_str,
    }


@task(name="submit-job", retries=3, retry_delay_seconds=2)
async def submit_job(
    job_def: dict,
    client: SlurmClient | None = None,
) -> int:
    """POST to Mock Slurm; returns integer job_id."""
    c = client or SlurmClient(SLURM_URL)
    return await c.submit_job(
        handler_path=job_def.get("handler_path", ""),
        payload=job_def.get("payload", {}),
        device=job_def.get("device", "aer_simulator"),
        shots=job_def.get("shots", 1024),
        ir_payload=job_def.get("ir_payload"),
        cargo_toml=job_def.get("cargo_toml"),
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
        await asyncio.sleep(poll_interval)
        elapsed += poll_interval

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
