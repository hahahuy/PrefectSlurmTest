from __future__ import annotations

import httpx


class SlurmClient:
    """Async HTTP client for the Mock Slurm REST API."""

    def __init__(self, base_url: str = "http://localhost:8001") -> None:
        self.base_url = base_url.rstrip("/")

    async def submit_job(
        self,
        handler_path: str = "",
        payload: dict = None,
        device: str = "aer_simulator",
        shots: int = 1024,
        ir_payload: str | None = None,
        cargo_toml: str | None = None,
    ) -> int:
        if payload is None:
            payload = {}
        body: dict = {
            "handler_path": handler_path,
            "payload": payload,
            "device": device,
            "shots": shots,
        }
        if ir_payload is not None:
            body["ir_payload"] = ir_payload
        if cargo_toml is not None:
            body["cargo_toml"] = cargo_toml
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{self.base_url}/jobs",
                json=body,
                timeout=10.0,
            )
            resp.raise_for_status()
            return resp.json()["job_id"]

    async def get_job_status(self, job_id: int) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{self.base_url}/jobs/{job_id}", timeout=10.0
            )
            resp.raise_for_status()
            return resp.json()

    async def get_output(self, job_id: int) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{self.base_url}/jobs/{job_id}/output", timeout=10.0
            )
            resp.raise_for_status()
            return resp.json()

    async def cancel_job(self, job_id: int) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.request(
                "DELETE", f"{self.base_url}/jobs/{job_id}", timeout=10.0
            )
            resp.raise_for_status()
            return resp.json()
