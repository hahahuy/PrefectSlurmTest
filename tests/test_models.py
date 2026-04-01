# tests/test_models.py
import unittest
from datetime import datetime, timezone
from src.mock_slurm.models import (
    JobState, StepState, JobSubmit, StepInfo, JobRecord, JobSubmitResponse
)


class TestModels(unittest.TestCase):

    def test_job_state_values(self):
        self.assertEqual(JobState.PENDING.value, "PENDING")
        self.assertEqual(JobState.RUNNING.value, "RUNNING")
        self.assertEqual(JobState.COMPLETED.value, "COMPLETED")
        self.assertEqual(JobState.FAILED.value, "FAILED")
        self.assertEqual(JobState.CANCELLED.value, "CANCELLED")
        self.assertEqual(JobState.TIMEOUT.value, "TIMEOUT")

    def test_step_state_values(self):
        self.assertEqual(StepState.PENDING.value, "PENDING")
        self.assertEqual(StepState.RUNNING.value, "RUNNING")
        self.assertEqual(StepState.COMPLETED.value, "COMPLETED")
        self.assertEqual(StepState.FAILED.value, "FAILED")

    def test_job_submit_defaults(self):
        req = JobSubmit(
            handler_path="src/test/handler.py",
            payload={"qubit_number": 2},
        )
        self.assertEqual(req.device, "aer_simulator")
        self.assertEqual(req.shots, 1024)

    def test_step_info_defaults(self):
        step = StepInfo(name="prepare")
        self.assertEqual(step.state, StepState.PENDING)
        self.assertIsNone(step.error)

    def test_job_record_has_three_steps(self):
        record = JobRecord(
            job_id=1000,
            handler_path="src/test/handler.py",
            payload={},
            device="aer_simulator",
            shots=10,
            submitted_at=datetime.now(timezone.utc),
        )
        self.assertEqual(len(record.steps), 4)
        self.assertEqual(record.steps[0].name, "prepare")
        self.assertEqual(record.steps[1].name, "execute")
        self.assertEqual(record.steps[2].name, "analyse")
        self.assertEqual(record.steps[3].name, "finalize")

    def test_job_submit_response(self):
        resp = JobSubmitResponse(job_id=1042)
        self.assertEqual(resp.job_id, 1042)


if __name__ == "__main__":
    unittest.main()
