from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class JobState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class StepState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class StepInfo(BaseModel):
    name: str
    state: StepState = StepState.PENDING
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_s: Optional[float] = None
    error: Optional[str] = None


class JobSubmit(BaseModel):
    handler_path: str = ""
    payload: dict
    device: str = "aer_simulator"
    shots: int = 1024
    ir_payload: Optional[str] = None
    cargo_toml: Optional[str] = None

    @model_validator(mode="after")
    def _require_handler_or_ir(self) -> "JobSubmit":
        if not self.handler_path and self.ir_payload is None:
            raise ValueError(
                "JobSubmit requires at least one of 'handler_path' or 'ir_payload'"
            )
        return self


class JobRecord(BaseModel):
    job_id: int
    handler_path: str = ""
    payload: dict
    device: str
    shots: int
    state: JobState = JobState.PENDING
    submitted_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    steps: list[StepInfo] = Field(
        default_factory=lambda: [
            StepInfo(name="prepare"),
            StepInfo(name="execute"),
            StepInfo(name="analyse"),
            StepInfo(name="finalize"),
        ]
    )
    error: Optional[str] = None
    ir_payload: Optional[str] = None
    cargo_toml: Optional[str] = None


class JobSubmitResponse(BaseModel):
    job_id: int
