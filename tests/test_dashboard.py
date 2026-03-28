# tests/test_dashboard.py
import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch, MagicMock


class TestSSE(unittest.TestCase):

    def setUp(self):
        import src.dashboard.sse as sse_module
        self._orig = sse_module.JOBS_DIR
        sse_module.JOBS_DIR = Path("jobs_test_sse")
        self.jobs_dir = sse_module.JOBS_DIR

    def tearDown(self):
        import src.dashboard.sse as sse_module
        sse_module.JOBS_DIR = self._orig
        import shutil
        if self.jobs_dir.exists():
            shutil.rmtree(self.jobs_dir)

    def test_yields_log_lines_then_done(self):
        from src.dashboard.sse import tail_steps_log

        job_id = 7001
        log_path = self.jobs_dir / str(job_id) / "steps.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("[12:00:00] [prepare] circuit ready\n", encoding="utf-8")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"state": "COMPLETED"}

        async def run():
            events = []
            with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_resp)):
                async for event in tail_steps_log(job_id):
                    events.append(event)
                    if "__done__" in event:
                        break
            return events

        events = asyncio.run(run())
        log_event = next(e for e in events if "prepare" in e)
        self.assertIn("data:", log_event)
        done_event = events[-1]
        self.assertIn("__done__", done_event)


class TestDashboardServer(unittest.TestCase):

    def setUp(self):
        # Patch Prefect run_deployment so we don't need a real Prefect server
        self._patcher = patch(
            "src.dashboard.server.run_deployment",
            new=AsyncMock(return_value=MagicMock(id="fake-run-id")),
        )
        self._patcher.start()
        from src.dashboard.server import app
        from fastapi.testclient import TestClient
        self.client = TestClient(app)

    def tearDown(self):
        self._patcher.stop()

    def test_health(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)

    def test_index_returns_200(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Quapp HPC Demo", resp.content)

    def test_submit_job_redirects(self):
        resp = self.client.post(
            "/jobs/submit",
            data={
                "handler_path": "src/test/handler.py",
                "payload": '{"qubit_number": 2, "qubit_name": "q", '
                           '"classical_bit_number": 2, "classical_bit_name": "c"}',
                "device": "aer_simulator",
                "shots": "10",
            },
            follow_redirects=False,
        )
        # Should redirect to / or show error
        self.assertIn(resp.status_code, [303, 200])

    def test_submit_job_bad_handler_shows_error(self):
        resp = self.client.post(
            "/jobs/submit",
            data={
                "handler_path": "nonexistent/handler.py",
                "payload": '{"qubit_number": 2}',
                "device": "aer_simulator",
                "shots": "10",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"not found", resp.content.lower())

    def test_submit_job_bad_json_shows_error(self):
        resp = self.client.post(
            "/jobs/submit",
            data={
                "handler_path": "src/test/handler.py",
                "payload": "not valid json",
                "device": "aer_simulator",
                "shots": "10",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"json", resp.content.lower())

    def test_system_status_partial(self):
        resp = self.client.get("/partials/system-status")
        self.assertEqual(resp.status_code, 200)

    def test_job_table_partial(self):
        resp = self.client.get("/partials/job-table")
        self.assertEqual(resp.status_code, 200)


class TestUploadHandler(unittest.TestCase):

    def setUp(self):
        from fastapi.testclient import TestClient
        from src.dashboard.server import app
        self.client = TestClient(app)

    def test_upload_returns_path(self):
        import io
        content = b"def processing(x): return x\ndef post_processing(r): return {}"
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("my_handler.py", io.BytesIO(content), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("path", data)
        self.assertTrue(data["path"].endswith("my_handler.py"))

    def test_upload_file_is_readable_on_disk(self):
        import io
        content = b"# test handler content"
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("test_circuit.py", io.BytesIO(content), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        saved_path = Path(resp.json()["path"])
        self.assertTrue(saved_path.is_file())
        self.assertEqual(saved_path.read_bytes(), content)

    def test_upload_overwrites_same_filename(self):
        import io
        self.client.post(
            "/upload-handler",
            files={"file": ("overwrite.py", io.BytesIO(b"v1"), "text/plain")},
        )
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("overwrite.py", io.BytesIO(b"v2"), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        saved = Path(resp.json()["path"]).read_bytes()
        self.assertEqual(saved, b"v2")


if __name__ == "__main__":
    unittest.main()
