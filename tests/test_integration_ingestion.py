# tests/test_integration_ingestion.py
"""
Integration test: Qiskit handler -> ingest() -> ir_payload -> Scheduler.submit()
-> execute_job() Prepare step loads from ir_payload -> execution completes.

Requires: pytest, qiskit >= 1.0, qiskit-aer installed.
Does NOT start a live FastAPI server — tests the scheduler/executor directly.
"""
import tempfile
import time
import unittest
from pathlib import Path

from qiskit import QuantumCircuit, qasm3


HANDLER_SOURCE = """
from qiskit import QuantumCircuit

def circuit_preparation_fn():
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc

def post_processing_fn(result):
    counts = result.get_counts()
    return {"counts": counts}
"""


class TestIngestionToExecution(unittest.TestCase):
    def _write_handler(self, tmp: str) -> Path:
        p = Path(tmp) / "bell_handler.py"
        p.write_text(HANDLER_SOURCE, encoding="utf-8")
        return p

    def test_qiskit_handler_ingested_and_executed_via_ir_payload(self):
        """Full path: .py -> ingest() -> NormalizedJobSpec -> JobSubmit(ir_payload) ->
        Scheduler.submit() -> execute_job() completes with COMPLETED state."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        with tempfile.TemporaryDirectory() as tmp:
            handler_path = self._write_handler(tmp)

            # Step 1: Ingest
            spec = ingest(source_path=handler_path, payload={}, shots=128)
            self.assertIn("OPENQASM 3", spec.qasm3_str)
            self.assertEqual(spec.source_language, "qiskit")
            self.assertEqual(spec.metadata.num_qubits, 2)

            # Step 2: Submit via Scheduler using ir_payload
            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(
                handler_path="",
                payload={},
                shots=128,
                ir_payload=spec.qasm3_str,
            )
            job_id = scheduler.submit(req)

            # Step 3: Wait for completion (max 30s)
            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record, "No record found for job_id")
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )

    def test_qasm3_file_ingested_and_executed(self):
        """A raw .qasm OPENQASM 3 file should pass through ingestion unchanged
        and execute correctly."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        qc = QuantumCircuit(1)
        qc.h(0)
        qc.measure_all()
        qasm_str = qasm3.dumps(qc)

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "simple.qasm"
            src.write_text(qasm_str, encoding="utf-8")

            spec = ingest(source_path=src, payload={}, shots=64)
            self.assertEqual(spec.source_language, "qasm3")

            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(handler_path="", payload={}, shots=64, ir_payload=spec.qasm3_str)
            job_id = scheduler.submit(req)

            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record)
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )

    def test_qasm2_file_ingested_and_executed(self):
        """A .qasm OPENQASM 2.0 file is converted to QASM3 and executed."""
        from src.ingestion.pipeline import ingest
        from src.mock_slurm.models import JobState, JobSubmit
        from src.mock_slurm.scheduler import Scheduler

        qasm2_str = (
            'OPENQASM 2.0;\n'
            'include "qelib1.inc";\n'
            'qreg q[2];\n'
            'creg c[2];\n'
            'h q[0];\n'
            'cx q[0],q[1];\n'
            'measure q[0] -> c[0];\n'
            'measure q[1] -> c[1];\n'
        )

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "bell.qasm"
            src.write_text(qasm2_str, encoding="utf-8")

            spec = ingest(source_path=src, payload={}, shots=256)
            self.assertEqual(spec.source_language, "qasm2")
            self.assertIn("OPENQASM 3", spec.qasm3_str)

            jobs_dir = Path(tmp) / "jobs"
            jobs_dir.mkdir()
            scheduler = Scheduler(max_workers=1, jobs_dir=jobs_dir)
            req = JobSubmit(handler_path="", payload={}, shots=256, ir_payload=spec.qasm3_str)
            job_id = scheduler.submit(req)

            deadline = time.time() + 30.0
            record = None
            while time.time() < deadline:
                record = scheduler.get(job_id)
                if record and record.state in (
                    JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED
                ):
                    break
                time.sleep(0.25)

            self.assertIsNotNone(record)
            self.assertEqual(
                record.state,
                JobState.COMPLETED,
                f"Job ended in {record.state}: {record.error}",
            )


if __name__ == "__main__":
    unittest.main()
