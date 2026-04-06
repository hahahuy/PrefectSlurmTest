# tests/test_scheduler_ir.py
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from src.mock_slurm.models import JobRecord, JobSubmit
from src.mock_slurm.scheduler import Scheduler


class TestSchedulerIrPayload(unittest.TestCase):
    def setUp(self):
        # Patch execute_job to avoid actual execution
        self._patcher = patch("src.mock_slurm.scheduler.execute_job")
        self._mock_execute = self._patcher.start()
        self._scheduler = Scheduler(max_workers=1)

    def tearDown(self):
        self._patcher.stop()

    def test_ir_payload_propagated_to_record(self):
        qasm = "OPENQASM 3.0;\nqubit[1] q;\nh q[0];"
        req = JobSubmit(handler_path="", payload={}, ir_payload=qasm)
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertIsNotNone(record)
        self.assertEqual(record.ir_payload, qasm)

    def test_no_ir_payload_stays_none(self):
        req = JobSubmit(handler_path="/fake/handler.py", payload={})
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertIsNone(record.ir_payload)

    def test_handler_path_propagated(self):
        req = JobSubmit(handler_path="/handlers/bell.py", payload={"x": 1})
        job_id = self._scheduler.submit(req)
        record = self._scheduler.get(job_id)
        self.assertEqual(record.handler_path, "/handlers/bell.py")


if __name__ == "__main__":
    unittest.main()
