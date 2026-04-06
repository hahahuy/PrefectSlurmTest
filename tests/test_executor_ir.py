# tests/test_executor_ir.py
import io
import base64
import json
import threading
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

from qiskit import QuantumCircuit, qasm3, qpy

from src.mock_slurm.models import JobRecord, JobState, StepState
from src.mock_slurm.executor import execute_job, JOBS_DIR


def _make_record(job_id: int, ir_payload: str | None = None, handler_path: str = "") -> JobRecord:
    return JobRecord(
        job_id=job_id,
        handler_path=handler_path,
        payload={},
        device="aer_simulator",
        shots=128,
        submitted_at=datetime.now(timezone.utc),
        ir_payload=ir_payload,
    )


def _bell_qasm3() -> str:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qasm3.dumps(qc)


class TestExecutorIrPayload(unittest.TestCase):
    def test_ir_payload_skips_load_handler(self):
        """_load_handler must NOT be called when ir_payload is present."""
        qasm_str = _bell_qasm3()
        record = _make_record(job_id=90002, ir_payload=qasm_str)
        cancel = threading.Event()
        cancel.set()  # Cancel immediately after prepare

        from src.mock_slurm import executor as _exec
        with tempfile.TemporaryDirectory() as tmp:
            orig = _exec.JOBS_DIR
            _exec.JOBS_DIR = Path(tmp)
            try:
                with patch("src.mock_slurm.executor._load_handler") as mock_lh:
                    execute_job(record, cancel)
                    mock_lh.assert_not_called()
            finally:
                _exec.JOBS_DIR = orig

    def test_ir_payload_prepare_step_completes(self):
        """Prepare step state is COMPLETED when ir_payload is a valid QASM3 string."""
        qasm_str = _bell_qasm3()
        record = _make_record(job_id=90003, ir_payload=qasm_str)
        cancel = threading.Event()
        # Don't set cancel flag - let prepare complete normally

        from src.mock_slurm import executor as _exec
        with tempfile.TemporaryDirectory() as tmp:
            orig = _exec.JOBS_DIR
            _exec.JOBS_DIR = Path(tmp)
            try:
                with patch("src.mock_slurm.executor._run_circuit") as mock_run:
                    # Mock execute step to prevent actual circuit execution
                    mock_run.return_value = {"counts": {}}
                    execute_job(record, cancel)
            finally:
                _exec.JOBS_DIR = orig

        prepare_step = record.steps[0]
        self.assertEqual(prepare_step.state, StepState.COMPLETED, prepare_step.error)


if __name__ == "__main__":
    unittest.main()
