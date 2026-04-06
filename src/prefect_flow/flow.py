from __future__ import annotations

import os
from typing import Any

from prefect import flow

from .tasks import setup_job, submit_job, poll_status, collect_result

SLURM_URL = os.getenv("SLURM_URL", "http://localhost:8001")

POLL_INTERVAL = float(os.getenv("POLL_INTERVAL_SECONDS", "2.0"))
MAX_POLL = float(os.getenv("MAX_POLL_SECONDS", "300.0"))


@flow(name="quantum-hpc-job", log_prints=True)
async def quantum_hpc_job(
    handler_path: str,
    payload: dict,
    device: str = "aer_simulator",
    shots: int = 1024,
    cargo_toml: str | None = None,
) -> dict:
    """
    Full Quapp HPC pipeline:
      setup_job → submit_job → poll_status → collect_result
    """
    print(f"[flow] handler={handler_path}  device={device}  shots={shots}")

    job_def = setup_job(
        handler_path=handler_path,
        payload=payload,
        device=device,
        shots=shots,
        cargo_toml=cargo_toml,
    )

    job_id = await submit_job(job_def=job_def)
    print(f"[flow] submitted job_id={job_id}")

    final_state = await poll_status(
        job_id=job_id,
        poll_interval=POLL_INTERVAL,
        max_poll_seconds=MAX_POLL,
    )
    print(f"[flow] job_id={job_id} finished with state={final_state}")

    output = await collect_result(job_id=job_id)
    print(f"[flow] result collected, total_shots={output.get('total_shots')}")
    return output


if __name__ == "__main__":
    # python -m src.prefect_flow.flow
    # Serves the flow as a deployment for the Prefect worker to pick up.
    quantum_hpc_job.serve(name="default")
