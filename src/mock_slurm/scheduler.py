from __future__ import annotations

import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .executor import execute_job
from .models import JobRecord, JobState, JobSubmit, StepInfo


_JOB_TTL_DAYS = int(os.getenv("JOB_TTL_DAYS", "7"))


def _next_id_from_disk(jobs_dir: Path = Path("jobs"), start: int = 1000) -> int:
    """Return max(existing job IDs on disk) + 1, or `start` if none exist."""
    try:
        existing = [int(p.name) for p in jobs_dir.iterdir() if p.is_dir() and p.name.isdigit()]
    except FileNotFoundError:
        existing = []
    return max(existing, default=start - 1) + 1


def _cleanup_loop(jobs_dir: Path, ttl_days: int) -> None:
    """Background daemon: delete job directories whose mtime exceeds ttl_days."""
    while True:
        time.sleep(3600)
        cutoff = datetime.now(timezone.utc) - timedelta(days=ttl_days)
        try:
            for job_dir in jobs_dir.iterdir():
                if job_dir.is_dir() and job_dir.name.isdigit():
                    mtime = datetime.fromtimestamp(
                        job_dir.stat().st_mtime, tz=timezone.utc
                    )
                    if mtime < cutoff:
                        shutil.rmtree(job_dir, ignore_errors=True)
        except Exception:
            pass


class Scheduler:
    def __init__(self, max_workers: int = 4, jobs_dir: Path | None = None) -> None:
        self._jobs: dict[int, JobRecord] = {}
        self._cancel_flags: dict[int, threading.Event] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        _dir = jobs_dir or Path("jobs")
        self._jobs_dir = _dir
        self._next_id = _next_id_from_disk(_dir)
        _t = threading.Thread(
            target=_cleanup_loop,
            args=(_dir, _JOB_TTL_DAYS),
            daemon=True,
            name="job-ttl-cleanup",
        )
        _t.start()

    def submit(self, req: JobSubmit) -> int:
        with self._lock:
            job_id = self._next_id
            self._next_id += 1
            cancel_flag = threading.Event()
            record = JobRecord(
                job_id=job_id,
                handler_path=req.handler_path,
                payload=req.payload,
                device=req.device,
                shots=req.shots,
                submitted_at=datetime.now(timezone.utc),
                ir_payload=req.ir_payload,
                cargo_toml=req.cargo_toml,
            )
            self._jobs[job_id] = record
            self._cancel_flags[job_id] = cancel_flag
        self._executor.submit(execute_job, record, cancel_flag, self._jobs_dir)
        return job_id

    def get(self, job_id: int) -> Optional[JobRecord]:
        return self._jobs.get(job_id)

    def list_all(self) -> list[JobRecord]:
        with self._lock:
            return list(self._jobs.values())

    def cancel(self, job_id: int) -> bool:
        flag = self._cancel_flags.get(job_id)
        if flag is None:
            return False
        flag.set()
        record = self._jobs.get(job_id)
        if record and record.state in (JobState.PENDING, JobState.RUNNING):
            record.state = JobState.CANCELLED
            record.finished_at = datetime.now(timezone.utc)
        return True


# Module-level singleton used by the FastAPI server
scheduler = Scheduler()
