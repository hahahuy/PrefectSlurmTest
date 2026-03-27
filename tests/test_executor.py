# tests/test_executor.py
import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone

from src.mock_slurm.models import JobRecord, JobState, StepState


def _make_record(job_id: int = 9001) -> JobRecord:
    return JobRecord(
        job_id=job_id,
        handler_path="src/test/handler.py",
        payload={"qubit_number": 2, "qubit_name": "q",
                 "classical_bit_number": 2, "classical_bit_name": "c"},
        device="aer_simulator",
        shots=10,
        submitted_at=datetime.now(timezone.utc),
    )


class TestExecutor(unittest.TestCase):

    def setUp(self):
        # Redirect jobs dir to a temp location for tests
        import src.mock_slurm.executor as ex
        self._orig_jobs_dir = ex.JOBS_DIR
        ex.JOBS_DIR = Path("jobs_test")
        self.jobs_dir = ex.JOBS_DIR

    def tearDown(self):
        import src.mock_slurm.executor as ex
        ex.JOBS_DIR = self._orig_jobs_dir
        import shutil
        if self.jobs_dir.exists():
            shutil.rmtree(self.jobs_dir)

    def test_happy_path_completes(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record()
        cancel_flag = threading.Event()
        execute_job(record, cancel_flag)
        self.assertEqual(record.state, JobState.COMPLETED)
        for step in record.steps:
            self.assertEqual(step.state, StepState.COMPLETED)
            self.assertIsNotNone(step.duration_s)

    def test_artifacts_written_to_disk(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record(9002)
        cancel_flag = threading.Event()
        execute_job(record, cancel_flag)
        job_dir = self.jobs_dir / str(record.job_id)
        self.assertTrue((job_dir / "circuit.json").exists())
        self.assertTrue((job_dir / "result.json").exists())
        self.assertTrue((job_dir / "output.json").exists())
        self.assertTrue((job_dir / "steps.log").exists())

    def test_output_json_has_counts(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record(9003)
        cancel_flag = threading.Event()
        execute_job(record, cancel_flag)
        output = json.loads(
            (self.jobs_dir / str(record.job_id) / "output.json").read_text()
        )
        self.assertIn("counts", output)
        self.assertIn("total_shots", output)

    def test_cancel_before_execute_stops_job(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record(9004)
        cancel_flag = threading.Event()
        cancel_flag.set()  # cancel immediately
        execute_job(record, cancel_flag)
        self.assertEqual(record.state, JobState.CANCELLED)

    def test_bad_handler_path_fails_at_prepare(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record(9005)
        record.handler_path = "nonexistent/handler.py"
        cancel_flag = threading.Event()
        execute_job(record, cancel_flag)
        self.assertEqual(record.state, JobState.FAILED)
        self.assertEqual(record.steps[0].state, StepState.FAILED)
        self.assertIsNotNone(record.error)

    def test_steps_log_contains_step_names(self):
        from src.mock_slurm.executor import execute_job
        record = _make_record(9006)
        cancel_flag = threading.Event()
        execute_job(record, cancel_flag)
        log = (self.jobs_dir / str(record.job_id) / "steps.log").read_text()
        self.assertIn("[prepare]", log)
        self.assertIn("[execute]", log)
        self.assertIn("[finalize]", log)


if __name__ == "__main__":
    unittest.main()
