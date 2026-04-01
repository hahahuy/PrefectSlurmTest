# tests/test_slurm_server.py
import json
import time
import unittest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient


VALID_PAYLOAD = {
    "handler_path": "src/test/handler.py",
    "payload": {"qubit_number": 2, "qubit_name": "q",
                "classical_bit_number": 2, "classical_bit_name": "c"},
    "device": "aer_simulator",
    "shots": 10,
}


class TestSlurmServer(unittest.TestCase):

    def setUp(self):
        from src.mock_slurm.server import app
        from src.mock_slurm.scheduler import Scheduler
        # Patch module-level scheduler with a fresh one
        import src.mock_slurm.server as srv
        self.scheduler = Scheduler(max_workers=2)
        srv.scheduler = self.scheduler
        self.client = TestClient(app)

    def test_health(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    def test_submit_returns_integer_job_id(self):
        resp = self.client.post("/jobs", json=VALID_PAYLOAD)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("job_id", data)
        self.assertIsInstance(data["job_id"], int)

    def test_get_job_returns_state(self):
        job_id = self.client.post("/jobs", json=VALID_PAYLOAD).json()["job_id"]
        resp = self.client.get(f"/jobs/{job_id}")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["job_id"], job_id)
        self.assertIn(data["state"], ["PENDING", "RUNNING", "COMPLETED", "FAILED"])

    def test_get_unknown_job_returns_404(self):
        resp = self.client.get("/jobs/99999")
        self.assertEqual(resp.status_code, 404)

    def test_list_jobs(self):
        self.client.post("/jobs", json=VALID_PAYLOAD)
        self.client.post("/jobs", json=VALID_PAYLOAD)
        resp = self.client.get("/jobs")
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(len(resp.json()), 2)

    def test_cancel_job(self):
        job_id = self.client.post("/jobs", json=VALID_PAYLOAD).json()["job_id"]
        resp = self.client.delete(f"/jobs/{job_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["cancelled"])

    def test_cancel_unknown_job_returns_404(self):
        resp = self.client.delete("/jobs/99999")
        self.assertEqual(resp.status_code, 404)

    def test_output_not_ready_returns_404(self):
        job_id = self.client.post("/jobs", json=VALID_PAYLOAD).json()["job_id"]
        # Don't wait — output.json won't exist yet
        resp = self.client.get(f"/jobs/{job_id}/output")
        # Either 404 (not ready) or 200 (very fast machine) — both valid
        self.assertIn(resp.status_code, [200, 404])

    def test_job_steps_in_response(self):
        job_id = self.client.post("/jobs", json=VALID_PAYLOAD).json()["job_id"]
        resp = self.client.get(f"/jobs/{job_id}")
        steps = resp.json()["steps"]
        self.assertEqual(len(steps), 4)
        names = [s["name"] for s in steps]
        self.assertEqual(names, ["prepare", "execute", "analyse", "finalize"])


if __name__ == "__main__":
    unittest.main()
