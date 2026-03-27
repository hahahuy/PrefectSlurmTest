# tests/test_scheduler.py
import time
import unittest
from datetime import datetime, timezone

from src.mock_slurm.models import JobState, JobSubmit


class TestScheduler(unittest.TestCase):

    def setUp(self):
        # Fresh scheduler instance per test
        from src.mock_slurm import scheduler as sched_module
        from src.mock_slurm.scheduler import Scheduler
        self.scheduler = Scheduler(max_workers=2)

    def _valid_req(self, job_id_hint: int = 0) -> JobSubmit:
        return JobSubmit(
            handler_path="src/test/handler.py",
            payload={"qubit_number": 2, "qubit_name": "q",
                     "classical_bit_number": 2, "classical_bit_name": "c"},
            shots=10,
        )

    def test_submit_returns_integer_id(self):
        job_id = self.scheduler.submit(self._valid_req())
        self.assertIsInstance(job_id, int)
        self.assertGreaterEqual(job_id, 1000)

    def test_submit_increments_id(self):
        id1 = self.scheduler.submit(self._valid_req())
        id2 = self.scheduler.submit(self._valid_req())
        self.assertEqual(id2, id1 + 1)

    def test_get_returns_record(self):
        job_id = self.scheduler.submit(self._valid_req())
        record = self.scheduler.get(job_id)
        self.assertIsNotNone(record)
        self.assertEqual(record.job_id, job_id)

    def test_get_unknown_returns_none(self):
        self.assertIsNone(self.scheduler.get(99999))

    def test_job_eventually_completes(self):
        job_id = self.scheduler.submit(self._valid_req())
        deadline = time.time() + 30
        while time.time() < deadline:
            record = self.scheduler.get(job_id)
            if record.state in (JobState.COMPLETED, JobState.FAILED):
                break
            time.sleep(0.5)
        self.assertEqual(record.state, JobState.COMPLETED)

    def test_cancel_sets_cancelled_state(self):
        # Submit then cancel immediately before job finishes
        job_id = self.scheduler.submit(self._valid_req())
        ok = self.scheduler.cancel(job_id)
        self.assertTrue(ok)
        # Give thread a moment to honour the flag
        time.sleep(0.2)
        record = self.scheduler.get(job_id)
        self.assertIn(record.state,
                      (JobState.CANCELLED, JobState.COMPLETED))

    def test_cancel_unknown_returns_false(self):
        self.assertFalse(self.scheduler.cancel(99999))

    def test_list_all_returns_all_jobs(self):
        id1 = self.scheduler.submit(self._valid_req())
        id2 = self.scheduler.submit(self._valid_req())
        jobs = self.scheduler.list_all()
        ids = [j.job_id for j in jobs]
        self.assertIn(id1, ids)
        self.assertIn(id2, ids)


if __name__ == "__main__":
    unittest.main()
